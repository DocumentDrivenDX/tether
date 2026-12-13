"""A lease is a row: the holder presents its token, and the heartbeat is the expiry time."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

from tether.stores.projections import SessionIndex
from tether.types.execution import Entry, NewEntry, SessionState
from tether.types.storage import (
    LeaseLost,
    RecoveredTurn,
    SessionClosed,
    SessionSummary,
    StorageLimits,
    TurnInProgress,
)

from .mutate import AppendOutcome, append_batch
from .records import load_index, parse_time, publish


@dataclass(frozen=True)
class Grant:
    token: str
    generation: int
    state: SessionState
    entries: tuple[Entry, ...]


def _lease(connection: sqlite3.Connection, session_id: str) -> tuple[object, ...] | None:
    return connection.execute(
        "SELECT token, turn_id, generation, expires_at FROM leases WHERE session_id=?",
        (session_id,),
    ).fetchone()


def _hold(connection: sqlite3.Connection, session_id: str, token: str, now: datetime) -> None:
    row = connection.execute(
        "SELECT expires_at FROM leases WHERE session_id=? AND token=?", (session_id, token)
    ).fetchone()
    if row is None or parse_time(row[0]) <= now:
        raise LeaseLost("lease_lost")


def acquire(
    connection: sqlite3.Connection,
    session_id: str,
    owner: str,
    turn_id: str,
    now: datetime,
    limits: StorageLimits,
) -> Grant:
    index = load_index(connection, session_id, owner)
    if index.summary.status == "closed":
        raise SessionClosed("session_closed")
    row = _lease(connection, session_id)
    if row is not None and parse_time(row[3]) > now:
        raise TurnInProgress("turn_in_progress")
    if row is not None and index.summary.active_turn_id is not None:
        _interrupt(connection, index, now, limits)
        index = load_index(connection, session_id, owner)
    generation = (int(row[2]) if row is not None and type(row[2]) is int else 0) + 1
    token = uuid4().hex
    expires = (now + timedelta(seconds=limits.lease_seconds)).isoformat()
    connection.execute(
        """INSERT INTO leases (session_id, owner, turn_id, token, generation, expires_at)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(session_id) DO UPDATE SET
             owner=excluded.owner, turn_id=excluded.turn_id, token=excluded.token,
             generation=excluded.generation, expires_at=excluded.expires_at""",
        (session_id, owner, turn_id, token, generation, expires),
    )
    return Grant(
        token,
        generation,
        index.state.model_copy(deep=True),
        tuple(entry.model_copy(deep=True) for entry in index.entries),
    )


def heartbeat(
    connection: sqlite3.Connection,
    session_id: str,
    token: str,
    now: datetime,
    limits: StorageLimits,
) -> None:
    _hold(connection, session_id, token, now)
    expires = (now + timedelta(seconds=limits.lease_seconds)).isoformat()
    connection.execute(
        "UPDATE leases SET expires_at=? WHERE session_id=? AND token=?",
        (expires, session_id, token),
    )


def release(
    connection: sqlite3.Connection,
    session_id: str,
    owner: str,
    token: str,
    now: datetime,
    limits: StorageLimits,
) -> None:
    row = connection.execute(
        "SELECT token FROM leases WHERE session_id=? AND token=?", (session_id, token)
    ).fetchone()
    if row is None:
        return
    index = load_index(connection, session_id, owner)
    if index.summary.active_turn_id is not None:
        _interrupt(connection, index, now, limits)
    connection.execute("DELETE FROM leases WHERE session_id=? AND token=?", (session_id, token))


def append_held(
    connection: sqlite3.Connection,
    session_id: str,
    owner: str,
    token: str,
    values: tuple[NewEntry, ...],
    now: datetime,
    limits: StorageLimits,
) -> AppendOutcome:
    _hold(connection, session_id, token, now)
    return append_batch(connection, session_id, owner, values, now, limits)


def recover_expired(
    connection: sqlite3.Connection, session_id: str, now: datetime, limits: StorageLimits
) -> RecoveredTurn | None:
    row = _lease(connection, session_id)
    if row is None or parse_time(row[3]) > now:
        return None
    owner = connection.execute(
        "SELECT owner FROM leases WHERE session_id=?", (session_id,)
    ).fetchone()
    if owner is None or not isinstance(owner[0], str):
        return None
    index = load_index(connection, session_id, owner[0])
    turn_id = index.summary.active_turn_id
    if turn_id is not None:
        _interrupt(connection, index, now, limits)
    token = row[0]
    if isinstance(token, str):
        connection.execute("DELETE FROM leases WHERE session_id=? AND token=?", (session_id, token))
    if turn_id is None:
        return None
    return RecoveredTurn(session_id=session_id, turn_id=turn_id, resumable=True)


def expired_ids(connection: sqlite3.Connection, now: datetime) -> tuple[str, ...]:
    rows = connection.execute("SELECT session_id, expires_at FROM leases").fetchall()
    return tuple(
        session_id
        for session_id, expires in rows
        if isinstance(session_id, str) and parse_time(expires) <= now
    )


def _interrupt(
    connection: sqlite3.Connection, index: SessionIndex, now: datetime, limits: StorageLimits
) -> SessionSummary:
    turn_id = index.summary.active_turn_id
    if turn_id is None:
        return index.summary
    before = len(index.entries)
    index.append(
        (NewEntry(kind="turn_ended", turn_id=turn_id, facts={"stop_reason": "interrupted"}),),
        now,
    )
    return publish(connection, index, tuple(index.entries[before:]), limits)
