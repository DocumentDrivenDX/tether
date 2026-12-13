"""Lease-held turn. Session and entry properties read the last committed cache."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol, TypeVar

from tether.types._entry_snapshot import EntrySnapshot
from tether.types.execution import CommitUnknown, Entry, NewEntry, SessionState
from tether.types.lifetime import WorkerLifetime
from tether.types.storage import IntegrityError, LeaseLost

from .leases import Grant
from .mutate import AppendOutcome

T = TypeVar("T")


class _Host(Protocol):
    @property
    def workers(self) -> WorkerLifetime: ...

    async def append(
        self, session_id: str, owner: str, token: str, entries: Sequence[NewEntry]
    ) -> AppendOutcome: ...

    async def heartbeat(self, session_id: str, token: str) -> None: ...


class TurnHandle:
    def __init__(
        self, store: _Host, session_id: str, owner: str, turn_id: str, grant: Grant
    ) -> None:
        self._store = store
        self._session_id = session_id
        self._owner = owner
        self._token = grant.token
        self.turn_id = turn_id
        self._state = grant.state
        self._entries = grant.entries
        self._lock = asyncio.Lock()
        self._closed = False
        self._lost = False
        self._poisoned = False

    @property
    def workers(self) -> WorkerLifetime:
        return self._store.workers

    @property
    def session(self) -> SessionState:
        return self._state.model_copy(deep=True)

    @property
    def entries(self) -> EntrySnapshot:
        return EntrySnapshot(self._entries)

    def seal(self) -> None:
        self._closed = True

    def _ready(self) -> None:
        if self._closed or self._lost:
            raise LeaseLost("lease_lost")
        if self._poisoned:
            raise CommitUnknown("turn_requires_reopen")

    async def _guard(self, operation: Callable[[], Awaitable[T]]) -> T:
        self._ready()
        try:
            value = await operation()
        except (asyncio.CancelledError, CommitUnknown, IntegrityError):
            self._poisoned = True
            raise
        except LeaseLost:
            self._lost = True
            raise
        self._ready()
        return value

    async def append_outcome(self, entries: Sequence[NewEntry]) -> AppendOutcome:
        self._ready()
        async with self._lock:
            outcome = await self._guard(
                lambda: self._store.append(self._session_id, self._owner, self._token, entries)
            )
            self._state = outcome.state
            self._entries = outcome.entries
            return outcome

    async def append(self, entries: Sequence[NewEntry]) -> tuple[Entry, ...]:
        return (await self.append_outcome(entries)).accepted

    async def heartbeat(self) -> None:
        self._ready()
        async with self._lock:
            await self._guard(lambda: self._store.heartbeat(self._session_id, self._token))
