"""One transaction writes a step's new entries, summary and change together."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from tether.stores.projections import SessionIndex, create_index
from tether.types.canonical import canonical
from tether.types.execution import Entry, EntryConflict, NewEntry, SessionState
from tether.types.mutations import CreateReceipt, created
from tether.types.storage import (
    IntegrityError,
    SessionArchive,
    SessionInit,
    SessionSummary,
    StorageLimits,
    StoreError,
    UnknownSession,
)

from .records import find_summary, insert_session, load_index, publish


@dataclass(frozen=True)
class AppendOutcome:
    accepted: tuple[Entry, ...]
    summary: SessionSummary
    state: SessionState
    entries: tuple[Entry, ...]


def create_session(
    connection: sqlite3.Connection,
    owner: str,
    init: SessionInit,
    now: datetime,
    limits: StorageLimits,
) -> CreateReceipt:
    if init.ref is not None:
        existing = find_summary(connection, owner, init.ref)
        if existing is not None:
            return CreateReceipt(summary=existing, disposition="existing")
    index = create_index(str(_new_id()), owner, init, now)
    _reject_oversized(index.init, limits)
    try:
        insert_session(connection, index)
    except sqlite3.IntegrityError:
        if init.ref is None:
            raise IntegrityError("sqlite_constraint") from None
        existing = find_summary(connection, owner, init.ref)
        if existing is None:
            raise IntegrityError("sqlite_constraint") from None
        return CreateReceipt(summary=existing, disposition="existing")
    return created(publish(connection, index, (), limits))


def append_batch(
    connection: sqlite3.Connection,
    session_id: str,
    owner: str,
    values: tuple[NewEntry, ...],
    now: datetime,
    limits: StorageLimits,
) -> AppendOutcome:
    index = load_index(connection, session_id, owner)
    before = len(index.entries)
    accepted = index.append(values, now)
    new = tuple(index.entries[before:])
    if new:
        _reject_batch(new, limits)
        summary = publish(connection, index, new, limits)
    else:
        summary = index.summary
    return AppendOutcome(
        tuple(entry.model_copy(deep=True) for entry in accepted),
        summary.model_copy(deep=True),
        index.state.model_copy(deep=True),
        tuple(entry.model_copy(deep=True) for entry in index.entries),
    )


def restore_session(
    connection: sqlite3.Connection,
    session: SessionArchive,
    created_at: datetime,
    limits: StorageLimits,
) -> SessionSummary:
    staged = create_index(session.state.id, session.state.owner, session.init, created_at)
    for entry in session.entries:
        staged.apply(entry)
    if staged.state != session.state:
        raise IntegrityError("archive_state_integrity")
    _reject_batch(session.entries, limits)
    owner_row = connection.execute(
        "SELECT owner FROM sessions WHERE id=?", (session.state.id,)
    ).fetchone()
    if owner_row is not None and owner_row[0] != session.state.owner:
        raise EntryConflict("archive_restore_conflict")
    try:
        existing = load_index(connection, session.state.id, session.state.owner)
    except UnknownSession:
        existing = None
    if existing is not None:
        return _same_archive(existing, staged, session)
    ref = session.init.ref
    if ref is not None and find_summary(connection, session.state.owner, ref):
        raise EntryConflict("archive_restore_conflict")
    insert_session(connection, staged)
    return publish(connection, staged, session.entries, limits).model_copy(deep=True)


def _same_archive(
    existing: SessionIndex, staged: SessionIndex, session: SessionArchive
) -> SessionSummary:
    staged.summary = staged.summary.model_copy(update={"last_seq": existing.summary.last_seq})
    if existing.entries != list(session.entries) or existing.view() != staged.view():
        raise EntryConflict("archive_restore_conflict")
    return existing.summary.model_copy(deep=True)


def _reject_batch(entries: tuple[Entry, ...], limits: StorageLimits) -> None:
    size = sum(len(canonical(entry.model_dump(mode="json"))) for entry in entries)
    if size > limits.max_batch_bytes:
        raise StoreError("batch_bytes")


def _reject_oversized(init: SessionInit, limits: StorageLimits) -> None:
    if len(canonical(init.model_dump(mode="json"))) + 1024 > limits.max_batch_bytes:
        raise StoreError("batch_bytes")


def _new_id() -> str:
    from uuid import uuid4

    return uuid4().hex
