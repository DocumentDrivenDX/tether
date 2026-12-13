"""One writer thread and a small reader pool. The event loop only waits for them."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Literal, TypeVar, cast

from tether.types.execution import CommitUnknown
from tether.types.storage import StorageLimits, StoreError

from .errors import map_error
from .schema import connect, ensure

T = TypeVar("T")
Work = Callable[[sqlite3.Connection], T]


class Job:
    def __init__(
        self,
        function: Work[object],
        future: asyncio.Future[object],
        loop: asyncio.AbstractEventLoop,
        *,
        write: bool,
        before_commit: Callable[[], None] | None,
    ) -> None:
        self.function = function
        self.future = future
        self.loop = loop
        self.write = write
        self.before_commit = before_commit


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
        self.poisoned = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._closed = False
        self._writer: threading.Thread | None = None
        self._writer_jobs = _Queue()
        self._readers: list[tuple[_Queue, threading.Thread]] = []
        self._next = 0
        self._active: set[asyncio.Future[object]] = set()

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
        self, function: Work[T], *, before_commit: Callable[[], None] | None = None
    ) -> T:
        return await self._call(function, write=True, before_commit=before_commit)

    async def read(self, function: Work[T]) -> T:
        return await self._call(function, write=False, before_commit=None)

    def ready(self) -> None:
        self._require_open(False)

    async def aclose(self) -> bool:
        if self._loop is None or asyncio.get_running_loop() is not self._loop:
            raise RuntimeError("wrong_event_loop")
        self._closed = True
        if self._active:
            _, pending = await asyncio.wait(set(self._active), timeout=self.limits.shutdown_seconds)
            if pending:
                return False
        await asyncio.to_thread(self._join)
        alive = (self._writer is not None and self._writer.is_alive()) or any(
            thread.is_alive() for _, thread in self._readers
        )
        return not alive

    async def _call(
        self,
        function: Work[T],
        *,
        write: bool,
        before_commit: Callable[[], None] | None,
    ) -> T:
        loop = self._require_open(write)
        if len(self._active) >= self.limits.max_pending_io:
            raise StoreError("io_capacity")
        future: asyncio.Future[object] = loop.create_future()
        future.add_done_callback(self._finished)
        self._active.add(future)
        job = Job(function, future, loop, write=write, before_commit=before_commit)
        if write:
            self._writer_jobs.put(job)
        else:
            self._readers[self._next % len(self._readers)][0].put(job)
            self._next += 1
        try:
            return cast(T, await asyncio.wait_for(asyncio.shield(future), self.limits.io_seconds))
        except TimeoutError:
            if write:
                self.poisoned = True
                raise CommitUnknown("sqlite_commit_unknown") from None
            raise StoreError("sqlite_unavailable") from None
        except asyncio.CancelledError:
            if write:
                self.poisoned = True
            raise

    def _require_open(self, write: bool) -> asyncio.AbstractEventLoop:
        if self._loop is None or asyncio.get_running_loop() is not self._loop:
            raise RuntimeError("wrong_event_loop")
        if self.poisoned:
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
        self._succeed_boot(ready)
        try:
            while True:
                job = self._writer_jobs.get()
                if job is None:
                    return
                _execute(connection, job)
        finally:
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
                _execute(connection, job)
        finally:
            connection.close()

    def _fail_boot(self, ready: asyncio.Future[None], error: Exception) -> None:
        if self._loop is not None:
            mapped = map_error(error, write=True, rolled_back=True)
            self._loop.call_soon_threadsafe(ready.set_exception, mapped)

    def _succeed_boot(self, ready: asyncio.Future[None]) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(ready.set_result, None)

    def _join(self) -> None:
        if self._writer is not None and self._writer.is_alive():
            self._writer_jobs.put(None)
            self._writer.join(self.limits.shutdown_seconds)
        for jobs, thread in self._readers:
            if thread.is_alive():
                jobs.put(None)
        for _, thread in self._readers:
            thread.join(self.limits.shutdown_seconds)


class _Queue:
    def __init__(self) -> None:
        import queue

        self._queue: queue.Queue[Job | None] = queue.Queue()

    def put(self, item: Job | None) -> None:
        self._queue.put(item)

    def get(self) -> Job | None:
        return self._queue.get()


def _execute(connection: sqlite3.Connection, job: Job) -> None:
    started = False
    try:
        connection.execute("BEGIN IMMEDIATE" if job.write else "BEGIN")
        started = True
        result = job.function(connection)
        if job.write and job.before_commit is not None:
            job.before_commit()
        connection.execute("COMMIT")
        started = False
    except Exception as error:
        rolled = _rollback(connection) if started or connection.in_transaction else True
        _finish(job, error=map_error(error, write=job.write, rolled_back=rolled))
        return
    _finish(job, result=result)


def _rollback(connection: sqlite3.Connection) -> bool:
    try:
        connection.execute("ROLLBACK")
    except sqlite3.Error:
        return False
    return True


def _finish(job: Job, *, result: object = None, error: Exception | None = None) -> None:
    def settle() -> None:
        if job.future.done():
            return
        if error is None:
            job.future.set_result(result)
        else:
            job.future.set_exception(error)

    job.loop.call_soon_threadsafe(settle)
