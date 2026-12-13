"""Optional multi-process session file. A network file system is not supported."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Self, TypeVar

from tether.ports.bound import ActorStore
from tether.stores.projections import patch_entries
from tether.types.execution import (
    Actor,
    Clock,
    CommitUnknown,
    NewEntry,
    WorkerOutstanding,
)
from tether.types.lifetime import WorkerLifetime
from tether.types.mutations import CreateReceipt, UpdateReceipt, updated
from tether.types.storage import (
    RecoveredTurn,
    SessionArchive,
    SessionInit,
    SessionPatch,
    SessionStore,
    SessionSummary,
    StorageLimits,
    StoreCapabilities,
)

from .handle import TurnHandle
from .leases import acquire, append_held, heartbeat, hold, recover_all, release
from .mutate import AppendOutcome, create_session, restore_session
from .reads import SqliteReads
from .threads import Check, SqliteThreads, Work

T = TypeVar("T")


def utc_now() -> datetime:
    return datetime.now(UTC)


class SqliteStore(SqliteReads):
    """Live store for one SQLite file shared by processes on this computer."""

    _before_commit: Callable[[], None] | None

    def __init__(
        self,
        threads: SqliteThreads,
        limits: StorageLimits,
        clock: Clock,
        capabilities: StoreCapabilities,
    ) -> None:
        super().__init__(threads, limits, clock, capabilities, WorkerLifetime())
        self._before_commit = None
        self._paired_close: Callable[[], Awaitable[bool]] | None = None

    def pair_close(self, closer: Callable[[], Awaitable[bool]]) -> None:
        """Close a paired history root with this store."""
        self._paired_close = closer

    @classmethod
    async def open(
        cls,
        path: str | Path,
        *,
        limits: StorageLimits | None = None,
        synchronous: Literal["FULL", "NORMAL"] = "FULL",
        busy_seconds: float = 5.0,
        max_pages: int | None = None,
        readers: int = 2,
        clock: Clock = utc_now,
    ) -> Self:
        chosen = _limits(limits)
        _validate(synchronous, busy_seconds, readers, chosen)
        threads = SqliteThreads(
            Path(path),
            chosen,
            synchronous=synchronous,
            busy_seconds=busy_seconds,
            max_pages=max_pages,
            readers=readers,
        )
        store = cls(
            threads,
            chosen,
            clock,
            StoreCapabilities(
                durability="os" if synchronous == "FULL" else "process",
                lease="cross_process",
                fencing=True,
                mutation_receipts=1,
            ),
        )
        try:
            await threads.start()
        except BaseException:
            await threads.abort_open()
            raise
        store.workers.check_loop()
        return store

    def for_actor(self, actor: Actor) -> SessionStore:
        self._check()
        return ActorStore(self, actor)

    async def aclose(self) -> bool:
        self.workers.check_loop()
        if self._closed and self._drained:
            return True
        self._closed = True
        self.workers.closed = True
        self._wake()
        threads_drained = False
        paired_drained = True
        try:
            threads_drained = await self._threads.aclose()
        finally:
            paired = self._paired_close
            if paired is not None:
                paired_drained = await paired()
        self._drained = threads_drained and paired_drained and not self.workers.active
        return self._drained

    async def wait_closed(self) -> bool:
        """Wait for all SQLite threads, paired history, and retained workers to finish."""
        self.workers.check_loop()
        self._closed = True
        self.workers.closed = True
        self._wake()
        threads_drained = await self._threads.wait_closed()
        while active := set(self.workers.active):
            await asyncio.wait(active)
        paired = self._paired_close
        paired_drained = await paired() if paired is not None else True
        self._drained = threads_drained and paired_drained and not self.workers.active
        return self._drained

    async def create(self, owner: str, init: SessionInit) -> SessionSummary:
        return (await self.create_with_receipt(owner, init)).summary

    async def create_with_receipt(self, owner: str, init: SessionInit) -> CreateReceipt:
        self._check()
        copied = init.model_copy(deep=True)
        return await self._write(
            lambda conn: create_session(conn, owner, copied, self._clock(), self._limits)
        )

    async def update(self, session_id: str, owner: str, patch: SessionPatch) -> SessionSummary:
        return (await self.update_with_receipt(session_id, owner, patch)).summary

    async def update_with_receipt(
        self, session_id: str, owner: str, patch: SessionPatch
    ) -> UpdateReceipt:
        self._check()
        values = patch_entries(patch.model_copy(deep=True))
        async with self.turn(session_id, owner, turn_id="update:" + _token()) as handle:
            outcome = await handle.append_outcome(values)
            receipt = updated(outcome.summary, outcome.accepted)
        return receipt

    @asynccontextmanager
    async def turn(
        self, session_id: str, owner: str, *, turn_id: str
    ) -> AsyncGenerator[TurnHandle, None]:
        self._check()
        if self.workers.busy(session_id):
            raise WorkerOutstanding("worker_outstanding")
        grant = await self._write(
            lambda conn: acquire(conn, session_id, owner, turn_id, self._clock, self._limits)
        )
        handle = TurnHandle(self, session_id, owner, turn_id, grant)
        try:
            yield handle
        except BaseException as error:
            handle.seal()
            if isinstance(error, CommitUnknown):
                self._threads.poisoned = True
            with suppress(BaseException):
                await self._finish_release(session_id, owner, grant.token)
            raise
        else:
            handle.seal()
            await self._finish_release(session_id, owner, grant.token)

    async def restore(self, session: SessionArchive, *, created_at: datetime) -> SessionSummary:
        self._check()
        if self.workers.busy(session.state.id):
            raise WorkerOutstanding("worker_outstanding")
        copied = session.model_copy(deep=True)
        return await self._write(
            lambda conn: restore_session(conn, copied, created_at, self._limits)
        )

    async def recover(self, *, now: datetime) -> tuple[RecoveredTurn, ...]:
        self._check()
        if now.tzinfo is None:
            raise ValueError("invalid_recovery_datetime")
        self.workers.check_loop()
        busy = frozenset(self.workers.active.values())
        return await self._write(
            lambda conn: recover_all(conn, now, self._clock, self._limits, busy=busy)
        )

    async def append(
        self, session_id: str, owner: str, token: str, entries: Sequence[NewEntry]
    ) -> AppendOutcome:
        self._check()
        values = tuple(entry.model_copy(deep=True) for entry in entries)
        return await self._write(
            lambda conn: append_held(
                conn, session_id, owner, token, values, self._clock, self._limits
            ),
            check=lambda conn: hold(conn, session_id, token, self._clock),
        )

    async def heartbeat(self, session_id: str, token: str) -> None:
        self._check()
        await self._write(
            lambda conn: heartbeat(conn, session_id, token, self._clock, self._limits),
            check=lambda conn: hold(conn, session_id, token, self._clock),
        )

    async def _finish_release(self, session_id: str, owner: str, token: str) -> None:
        task = asyncio.create_task(self._release(session_id, owner, token))
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
        try:
            task.result()
        finally:
            if cancelled:
                raise asyncio.CancelledError

    async def _release(self, session_id: str, owner: str, token: str) -> None:
        if self._threads.poisoned or self._closed:
            return
        await self._write(
            lambda conn: release(conn, session_id, owner, token, self._clock, self._limits)
        )

    async def _write(self, function: Work[T], *, check: Check | None = None) -> T:
        result = await self._threads.write(function, before_commit=self._before_commit, check=check)
        self._wake()
        return result


def _limits(limits: StorageLimits | None) -> StorageLimits:
    if limits is None:
        return StorageLimits(change_poll_seconds=0.25)
    return limits.model_copy(deep=True)


def _validate(synchronous: str, busy_seconds: float, readers: int, limits: StorageLimits) -> None:
    if synchronous not in {"FULL", "NORMAL"}:
        raise ValueError("sqlite_synchronous")
    if type(readers) is not int or not 1 <= readers <= 4:
        raise ValueError("sqlite_readers")
    if not 0 <= busy_seconds < limits.io_seconds:
        raise ValueError("sqlite_busy_timeout")


def _token() -> str:
    from uuid import uuid4

    return uuid4().hex
