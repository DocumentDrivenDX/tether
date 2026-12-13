"""Lease-held turn. Session and entry properties read the last committed cache."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from tether.types._entry_snapshot import EntrySnapshot
from tether.types.execution import Entry, NewEntry, SessionState
from tether.types.lifetime import WorkerLifetime

from .leases import Grant
from .mutate import AppendOutcome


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

    @property
    def workers(self) -> WorkerLifetime:
        return self._store.workers

    @property
    def session(self) -> SessionState:
        return self._state.model_copy(deep=True)

    @property
    def entries(self) -> EntrySnapshot:
        return EntrySnapshot(self._entries)

    async def append(self, entries: Sequence[NewEntry]) -> tuple[Entry, ...]:
        outcome = await self._store.append(
            self._session_id, self._owner, self._token, entries
        )
        self._state = outcome.state
        self._entries = outcome.entries
        return outcome.accepted

    async def heartbeat(self) -> None:
        await self._store.heartbeat(self._session_id, self._token)
