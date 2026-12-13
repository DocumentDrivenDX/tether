"""One writer thread and a small reader pool. The event loop only waits for them."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Literal, TypeVar, cast

from tether.types.execution import CommitUnknown
from tether.types.storage import StorageLimits, StoreError

from .errors import map_error
from .schema import connect, ensure

T = TypeVar("T")
Work = Callable[[sqlite3.Connection], T]
Check = Callable[[sqlite3.Connection], None]


class Job:
    def __init__(
        self,
        function: Work[object],
        future: asyncio.Future[object],
        loop: asyncio.AbstractEventLoop,
        *,
        write: bool,
        before_commit: Callable[[], None] | None,
        check: Check | None,
    ) -> None:
        self.function = function
        self.future = future
        self.loop = loop
        self.write = write
        self.before_commit = before_commit
        self.check = check
        self.cancelled = threading.Event()


class SqliteThreads:
    """Connections stay on the thread that opened them."""

    def __init__(
        self,
        path: Path,
        limits: StorageLimits,
        *,
        synchronous: Literal["FULL", "NORMAL"],
        busy_seconds: float,
        max_pages: int | None,
        readers: int,
    ) -> None:
        self.path = path
        self.limits = limits
        self.synchronous: Literal["FULL", "NORMAL"] = synchronous
        self.busy_seconds = busy_seconds
        self.max_pages = max_pages
        self.reader_count = readers
        self._poisoned = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._closed = False
        self._writer: threading.Thread | None = None
        self._writer_jobs = _Queue()
        self._writer_stopped = False
        self._readers: list[tuple[_Queue, threading.Thread]] = []
        self._readers_stopped: set[int] = set()
        self._conn_lock = threading.Lock()
        self._writer_conn: sqlite3.Connection | None = None
        self._next = 0
        self._active: set[asyncio.Future[object]] = set()

    @property
    def poisoned(self) -> bool:
        return self._poisoned.is_set()

    @poisoned.setter
    def poisoned(self, value: bool) -> None:
        if value:
            self._poisoned.set()
        else:
            self._poisoned.clear()

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        ready: asyncio.Future[None] = self._loop.create_future()
        self._writer = threading.Thread(
            target=self._write_loop, args=(ready,), name="tether-sqlite-writer"
        )
        self._writer.start()
        await ready
        await self.write(ensure)
        await self._open_readers()

    async def write(
        self,
        function: Work[T],
        *,
        before_commit: Callable[[], None] | None = None,
        check: Check | None = None,
    ) -> T:
        return await self._call(function, write=True, before_commit=before_commit, check=check)

    async def read(self, function: Work[T]) -> T:
        return await self._call(function, write=False, before_commit=None, check=None)

    def ready(self) -> None:
        self._require_open(False)

    def alive(self) -> bool:
        return (self._writer is not None and self._writer.is_alive()) or any(
            thread.is_alive() for _, thread in self._readers
        )

    def _signal_stop(self) -> None:
        if self._writer is not None and not self._writer_stopped:
            self._writer_stopped = True
            self._writer_jobs.put(None)
        for index, (jobs, _) in enumerate(self._readers):
            if index not in self._readers_stopped:
                self._readers_stopped.add(index)
                jobs.put(None)

    def _interrupt_writer(self) -> None:
        with self._conn_lock:
            conn = self._writer_conn
            if conn is not None:
                with suppress(sqlite3.Error):
                    conn.interrupt()

    async def aclose(self) -> bool:
        if self._loop is not None and asyncio.get_running_loop() is not self._loop:
            raise RuntimeError("wrong_event_loop")
        self._closed = True
        self._signal_stop()
        if self._active:
            _, pending = await asyncio.wait(set(self._active), timeout=self.limits.shutdown_seconds)
            if pending:
                return False
        await asyncio.to_thread(self._join, self.limits.shutdown_seconds)
        return not self.alive()

    async def wait_closed(self) -> bool:
        if self._loop is not None and asyncio.get_running_loop() is not self._loop:
            raise RuntimeError("wrong_event_loop")
        self._closed = True
        self._signal_stop()
        while active := set(self._active):
            await asyncio.wait(active)
        await asyncio.to_thread(self._join, None)
        return not self.alive()

    async def abort_open(self) -> None:
        """Stop and drain any threads started during a failed or cancelled open()."""
        self._closed = True
        self._poisoned.set()
        self._signal_stop()
        self._interrupt_writer()
        task = asyncio.create_task(self.wait_closed())
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                self._interrupt_writer()

    async def _call(
        self,
        function: Work[T],
        *,
        write: bool,
        before_commit: Callable[[], None] | None,
        check: Check | None,
    ) -> T:
        loop = self._require_open(write)
        if len(self._active) >= self.limits.max_pending_io:
            raise StoreError("io_capacity")
        future: asyncio.Future[object] = loop.create_future()
        future.add_done_callback(self._finished)
        self._active.add(future)
        job = Job(
            function,
            future,
            loop,
            write=write,
            before_commit=before_commit,
            check=check,
        )
        if write:
            self._writer_jobs.put(job)
        else:
            self._readers[self._next % len(self._readers)][0].put(job)
            self._next += 1
        try:
            return cast(T, await asyncio.wait_for(asyncio.shield(future), self.limits.io_seconds))
        except TimeoutError:
            job.cancelled.set()
            if write:
                self._poisoned.set()
                raise CommitUnknown("sqlite_commit_unknown") from None
            raise StoreError("sqlite_unavailable") from None
        except asyncio.CancelledError:
            job.cancelled.set()
            if write:
                self._poisoned.set()
            raise
        except CommitUnknown:
            if write:
                self._poisoned.set()
            raise

    def _require_open(self, write: bool) -> asyncio.AbstractEventLoop:
        if self._loop is None or asyncio.get_running_loop() is not self._loop:
            raise RuntimeError("wrong_event_loop")
        if self._poisoned.is_set():
            raise StoreError("store_requires_reopen")
        if self._closed:
            raise StoreError("sqlite_closed")
        if write and self._writer is None:
            raise StoreError("sqlite_closed")
        if not write and not self._readers:
            raise StoreError("sqlite_closed")
        return self._loop

    def _finished(self, future: asyncio.Future[object]) -> None:
        self._active.discard(future)
        if not future.cancelled():
            future.exception()

    async def _open_readers(self) -> None:
        loop = self._loop
        if loop is None:
            raise StoreError("sqlite_closed")
        for number in range(self.reader_count):
            ready: asyncio.Future[None] = loop.create_future()
            jobs: _Queue = _Queue()
            thread = threading.Thread(
                target=self._read_loop,
                args=(jobs, ready),
                name=f"tether-sqlite-reader-{number}",
            )
            self._readers.append((jobs, thread))
            thread.start()
            await ready

    def _write_loop(self, ready: asyncio.Future[None]) -> None:
        try:
            connection = connect(
                self.path,
                write=True,
                synchronous=self.synchronous,
                busy_seconds=self.busy_seconds,
                max_pages=self.max_pages,
            )
        except Exception as error:
            self._fail_boot(ready, error)
            return
        with self._conn_lock:
            self._writer_conn = connection
        self._succeed_boot(ready)
        try:
            while True:
                job = self._writer_jobs.get()
                if job is None:
                    return
                if self._poisoned.is_set() or job.cancelled.is_set():
                    _finish(job, error=StoreError("store_requires_reopen"))
                    continue
                _execute(connection, job, poison=self._poisoned)
        finally:
            with self._conn_lock:
                self._writer_conn = None
            connection.close()

    def _read_loop(self, jobs: _Queue, ready: asyncio.Future[None]) -> None:
        try:
            connection = connect(
                self.path,
                write=False,
                synchronous=self.synchronous,
                busy_seconds=self.busy_seconds,
                max_pages=None,
            )
        except Exception as error:
            self._fail_boot(ready, error)
            return
        self._succeed_boot(ready)
        try:
            while True:
                job = jobs.get()
                if job is None:
                    return
                if job.cancelled.is_set():
                    _finish(job, error=StoreError("sqlite_unavailable"))
                    continue
                _execute(connection, job, poison=None)
        finally:
            connection.close()

    def _fail_boot(self, ready: asyncio.Future[None], error: Exception) -> None:
        if self._loop is not None:
            mapped = map_error(error, write=True, rolled_back=True)

            def settle() -> None:
                if not ready.done():
                    ready.set_exception(mapped)

            self._loop.call_soon_threadsafe(settle)

    def _succeed_boot(self, ready: asyncio.Future[None]) -> None:
        if self._loop is not None:

            def settle() -> None:
                if not ready.done():
                    ready.set_result(None)

            self._loop.call_soon_threadsafe(settle)

    def _join(self, timeout: float | None) -> None:
        deadline = None if timeout is None else time.monotonic() + timeout
        candidates = (self._writer, *(thread for _, thread in self._readers))
        for thread in candidates:
            if thread is None or not thread.is_alive():
                continue
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            thread.join(remaining)


class _Queue:
    def __init__(self) -> None:
        import queue

        self._queue: queue.Queue[Job | None] = queue.Queue()

    def put(self, item: Job | None) -> None:
        self._queue.put(item)

    def get(self) -> Job | None:
        return self._queue.get()


def _execute(
    connection: sqlite3.Connection,
    job: Job,
    *,
    poison: threading.Event | None,
) -> None:
    started = False
    committing = False
    try:
        connection.execute("BEGIN IMMEDIATE" if job.write else "BEGIN")
        started = True
        result = job.function(connection)
        if job.write and job.before_commit is not None:
            job.before_commit()
        if job.write and job.check is not None:
            job.check(connection)
        committing = True
        connection.execute("COMMIT")
        committing = False
        started = False
    except Exception as error:
        if committing and not connection.in_transaction:
            rolled = False
        elif started or connection.in_transaction:
            rolled = _rollback(connection)
        else:
            rolled = True
        mapped = map_error(error, write=job.write, rolled_back=rolled)
        if job.write and poison is not None and (not rolled or isinstance(mapped, CommitUnknown)):
            poison.set()
        _finish(job, error=mapped)
        return
    _finish(job, result=result)


def _rollback(connection: sqlite3.Connection) -> bool:
    if not connection.in_transaction:
        return True
    try:
        connection.execute("ROLLBACK")
    except sqlite3.Error:
        return False
    return not connection.in_transaction


def _finish(job: Job, *, result: object = None, error: Exception | None = None) -> None:
    def settle() -> None:
        if job.future.done():
            return
        if error is None:
            job.future.set_result(result)
        else:
            job.future.set_exception(error)

    job.loop.call_soon_threadsafe(settle)
