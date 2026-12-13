"""Reads run on the reader pool and see the last committed transaction."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncGenerator
from typing import Literal

from tether.types.execution import Clock, Entry
from tether.types.lifetime import WorkerLifetime
from tether.types.storage import (
    ChangeGap,
    EffectPage,
    EntryPage,
    Page,
    PersistedChange,
    SessionQuery,
    SessionSnapshot,
    SessionSummary,
    SessionView,
    StorageLimits,
    StoreCapabilities,
    StoreError,
)

from . import records
from .threads import SqliteThreads


class SqliteReads:
    def __init__(
        self,
        threads: SqliteThreads,
        limits: StorageLimits,
        clock: Clock,
        capabilities: StoreCapabilities,
        workers: WorkerLifetime,
    ) -> None:
        self._threads = threads
        self._limits = limits
        self._clock = clock
        self.capabilities = capabilities
        self._workers = workers
        self._notice = asyncio.Event()
        self._waiting = asyncio.Event()
        self._closed = False
        self._drained = False

    @property
    def workers(self) -> WorkerLifetime:
        return self._workers

    def _check(self) -> None:
        self._threads.ready()
        if self._threads.poisoned:
            raise StoreError("store_requires_reopen")
        if self._closed:
            raise StoreError("sqlite_closed")

    def _limit(self, limit: int) -> None:
        self._check()
        if not 0 < limit <= self._limits.page_limit:
            raise ValueError("invalid_page")

    def _wake(self) -> None:
        previous, self._notice = self._notice, asyncio.Event()
        previous.set()

    async def get(self, session_id: str, owner: str) -> SessionView | None:
        self._check()
        return await self._threads.read(lambda conn: records.read_view(conn, session_id, owner))

    async def snapshot(self, session_id: str, owner: str) -> SessionSnapshot:
        self._check()

        def job(connection: sqlite3.Connection) -> SessionSnapshot:
            index = records.load_index(connection, session_id, owner)
            return SessionSnapshot(
                view=index.view(),
                through_index=len(index.entries) - 1,
                seq=records.watermark(connection, owner),
            ).model_copy(deep=True)

        return await self._threads.read(job)

    async def entries(
        self, session_id: str, owner: str, *, start: int, limit: int, reverse: bool = False
    ) -> EntryPage:
        self._limit(limit)
        if start < 0:
            raise ValueError("invalid_page")
        return await self._threads.read(
            lambda conn: records.entry_page(
                conn, session_id, owner, start=start, limit=limit, reverse=reverse
            )
        )

    async def list(
        self, query: SessionQuery, *, cursor: str | None = None, limit: int = 50
    ) -> Page[SessionSummary]:
        self._limit(limit)
        copied = query.model_copy(deep=True)
        return await self._threads.read(lambda conn: records.summaries(conn, copied, cursor, limit))

    async def find(self, owner: str, ref: str) -> SessionSummary | None:
        self._limit(1)
        return await self._threads.read(lambda conn: records.find_summary(conn, owner, ref))

    async def effects(
        self, session_id: str, owner: str, *, start: int = 0, limit: int = 50
    ) -> EffectPage:
        self._limit(limit)
        if start < 0:
            raise ValueError("invalid_page")
        return await self._threads.read(
            lambda conn: records.effects(conn, session_id, owner, start=start, limit=limit)
        )

    async def watermark(self, owner: str) -> int:
        self._limit(1)
        return await self._threads.read(lambda conn: records.watermark(conn, owner))

    async def lookup(
        self,
        session_id: str,
        owner: str,
        *,
        kind: Literal["key", "invocation", "model_call", "turn", "history_link"],
        value: str,
        limit: int = 1000,
        max_bytes: int | None = None,
    ) -> tuple[Entry, ...]:
        self._limit(limit)
        maximum = self._limits.max_batch_bytes if max_bytes is None else max_bytes
        if maximum <= 0:
            raise ValueError("invalid_read_bytes")
        return await self._threads.read(
            lambda conn: records.lookup(
                conn, session_id, owner, kind=kind, value=value, limit=limit, maximum=maximum
            )
        )

    async def changes(
        self, owner: str, *, session_id: str | None = None, since: int | None = None
    ) -> AsyncGenerator[PersistedChange, None]:
        self._limit(1)
        if session_id is not None:
            await self._threads.read(lambda conn: records.require_owner(conn, session_id, owner))
        position = await self._sequence(owner, since)
        while True:
            self._check()
            notice = self._notice
            start = position
            batch, gap = await self._threads.read(
                lambda conn, at=start: records.feed(conn, owner, at, self._limits.page_limit)
            )
            if gap:
                raise ChangeGap("too_old")
            if batch:
                for change in batch:
                    self._check()
                    position = change.seq
                    if session_id is None or change.session_id == session_id:
                        yield change.model_copy(deep=True)
                continue
            if notice.is_set():
                continue
            await self._wait(notice)

    async def _sequence(self, owner: str, since: int | None) -> int:
        current = await self.watermark(owner)
        position = current if since is None else since
        if position < 0 or position > current:
            raise ValueError("invalid_sequence")
        return position

    async def _wait(self, notice: asyncio.Event) -> None:
        self._waiting.set()
        try:
            async with asyncio.timeout(self._limits.change_poll_seconds):
                await notice.wait()
        except TimeoutError:
            return
