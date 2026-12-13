"""Load and store one session's projection inside the caller's transaction."""

from __future__ import annotations

import sqlite3
from datetime import datetime

from tether.stores.projections import SessionIndex, create_index
from tether.stores.queries import page
from tether.types.canonical import canonical
from tether.types.execution import Entry
from tether.types.storage import (
    EffectInfo,
    EffectPage,
    EntryPage,
    IntegrityError,
    Page,
    PersistedChange,
    SessionInit,
    SessionQuery,
    SessionSummary,
    SessionView,
    StorageLimits,
    StoreError,
    UnknownSession,
)


def summaries(
    connection: sqlite3.Connection, query: SessionQuery, cursor: str | None, limit: int
) -> Page[SessionSummary]:
    rows = connection.execute(
        "SELECT summary_json FROM sessions WHERE owner=?", (query.owner,)
    ).fetchall()
    loaded = [SessionSummary.model_validate_json(row[0]) for row in rows]
    return page(loaded, query, cursor, limit)


def find_summary(connection: sqlite3.Connection, owner: str, ref: str) -> SessionSummary | None:
    row = connection.execute(
        "SELECT summary_json FROM sessions WHERE owner=? AND ref=?", (owner, ref)
    ).fetchone()
    if row is None:
        return None
    return SessionSummary.model_validate_json(row[0]).model_copy(deep=True)


def watermark(connection: sqlite3.Connection, owner: str) -> int:
    row = connection.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM changes WHERE owner=?", (owner,)
    ).fetchone()
    if row is None or type(row[0]) is not int:
        raise IntegrityError("sqlite_sequence")
    return row[0]


def feed(
    connection: sqlite3.Connection, owner: str, position: int, limit: int
) -> tuple[tuple[PersistedChange, ...], bool]:
    minimum = connection.execute("SELECT MIN(seq) FROM changes WHERE owner=?", (owner,)).fetchone()
    if minimum is not None and type(minimum[0]) is int and position < minimum[0] - 1:
        return (), True
    rows = connection.execute(
        "SELECT seq, session_id, payload FROM changes WHERE owner=? AND seq>? ORDER BY seq LIMIT ?",
        (owner, position, limit),
    ).fetchall()
    if tuple(row[0] for row in rows) != tuple(range(position + 1, position + len(rows) + 1)):
        raise IntegrityError("change_sequence_integrity")
    loaded: list[PersistedChange] = []
    for seq, session_id, payload in rows:
        try:
            item = PersistedChange.model_validate_json(payload)
        except ValueError:
            raise IntegrityError("change_integrity") from None
        if item.seq != seq or item.session_id != session_id:
            raise IntegrityError("change_integrity")
        loaded.append(item)
    return tuple(loaded), False


def require_owner(connection: sqlite3.Connection, session_id: str, owner: str) -> None:
    row = connection.execute("SELECT owner FROM sessions WHERE id=?", (session_id,)).fetchone()
    if row is None or row[0] != owner:
        raise UnknownSession("unknown_session")


def entry_page(
    connection: sqlite3.Connection,
    session_id: str,
    owner: str,
    *,
    start: int,
    limit: int,
    reverse: bool,
) -> EntryPage:
    require_owner(connection, session_id, owner)
    count = _count(connection, session_id)
    if count == 0 or (not reverse and start >= count):
        return EntryPage(items=(), next_start=None)
    if reverse:
        rows = connection.execute(
            "SELECT payload FROM entries WHERE session_id=? AND idx<=? ORDER BY idx DESC LIMIT ?",
            (session_id, min(start, count - 1), limit + 1),
        ).fetchall()
    else:
        rows = connection.execute(
            "SELECT payload FROM entries WHERE session_id=? AND idx>=? ORDER BY idx LIMIT ?",
            (session_id, start, limit + 1),
        ).fetchall()
    chosen = rows[:limit]
    nxt = None
    if len(rows) > limit:
        nxt = Entry.model_validate_json(rows[limit][0]).index
    items = tuple(Entry.model_validate_json(row[0]) for row in chosen)
    return EntryPage(items=items, next_start=nxt)


def load_index(connection: sqlite3.Connection, session_id: str, owner: str) -> SessionIndex:
    row = connection.execute(
        "SELECT owner, init_json, summary_json FROM sessions WHERE id=?", (session_id,)
    ).fetchone()
    if row is None or row[0] != owner:
        raise UnknownSession("unknown_session")
    init = SessionInit.model_validate_json(row[1])
    stored = SessionSummary.model_validate_json(row[2])
    index = create_index(session_id, owner, init, stored.created_at)
    for (payload,) in connection.execute(
        "SELECT payload FROM entries WHERE session_id=? ORDER BY idx", (session_id,)
    ):
        index.apply(Entry.model_validate_json(payload))
    rebuilt = index.summary.model_copy(update={"last_seq": stored.last_seq})
    if rebuilt != stored:
        raise IntegrityError("projection_integrity")
    index.summary = rebuilt
    return index


def read_view(connection: sqlite3.Connection, session_id: str, owner: str) -> SessionView | None:
    try:
        index = load_index(connection, session_id, owner)
    except UnknownSession:
        return None
    return index.view().model_copy(deep=True)


def lookup(
    connection: sqlite3.Connection,
    session_id: str,
    owner: str,
    *,
    kind: str,
    value: str,
    limit: int,
    maximum: int,
) -> tuple[Entry, ...]:
    index = load_index(connection, session_id, owner)
    if kind == "key":
        found = index.keys.get(value)
        entries = (found,) if found is not None else ()
    else:
        entries = tuple(index.lookups.get((kind, value), ()))
    if len(entries) > limit:
        raise StoreError("lookup_limit")
    used = 0
    for entry in entries:
        used += len(canonical(entry.model_dump(mode="json")))
        if used > maximum:
            raise StoreError("lookup_bytes")
    return tuple(entry.model_copy(deep=True) for entry in entries)


def effects(
    connection: sqlite3.Connection, session_id: str, owner: str, *, start: int, limit: int
) -> EffectPage:
    index = load_index(connection, session_id, owner)
    chosen = sorted(
        (entry for entry in index.effects.values() if entry.index >= start),
        key=lambda entry: entry.index,
    )
    return EffectPage(
        items=tuple(
            EffectInfo(
                invocation_id=str(entry.facts["invocation_id"]),
                tool=str(entry.facts["tool"]),
                intent_index=entry.index,
                reason=str(entry.facts.get("reason") or "outcome_unknown"),
            )
            for entry in chosen[:limit]
        ),
        next_start=chosen[limit].index if len(chosen) > limit else None,
    )


def insert_session(connection: sqlite3.Connection, index: SessionIndex) -> None:
    summary = index.summary
    connection.execute(
        """INSERT INTO sessions (id, owner, ref, created_at, init_json, summary_json)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            index.state.id,
            index.state.owner,
            index.init.ref,
            summary.created_at.isoformat(),
            index.init.model_dump_json(),
            summary.model_dump_json(),
        ),
    )


def publish(
    connection: sqlite3.Connection,
    index: SessionIndex,
    entries: tuple[Entry, ...],
    limits: StorageLimits,
) -> SessionSummary:
    owner = index.state.owner
    row = connection.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM changes WHERE owner=?", (owner,)
    ).fetchone()
    if row is None or type(row[0]) is not int:
        raise IntegrityError("sqlite_sequence")
    seq = row[0] + 1
    summary = index.summary.model_copy(update={"last_seq": seq})
    change = PersistedChange(
        seq=seq,
        session_id=index.state.id,
        kind="updated",
        summary=summary,
        entries=entries,
    )
    connection.execute(
        "INSERT INTO changes (owner, seq, session_id, payload) VALUES (?, ?, ?, ?)",
        (owner, seq, index.state.id, change.model_dump_json()),
    )
    cutoff = seq - limits.feed_retention
    if cutoff > 0:
        connection.execute("DELETE FROM changes WHERE owner=? AND seq<=?", (owner, cutoff))
    for entry in entries:
        connection.execute(
            "INSERT INTO entries (session_id, idx, payload) VALUES (?, ?, ?)",
            (index.state.id, entry.index, entry.model_dump_json()),
        )
    connection.execute(
        "UPDATE sessions SET summary_json=? WHERE id=?",
        (summary.model_dump_json(), index.state.id),
    )
    _guard_size(connection, limits)
    index.summary = summary
    return summary


def _count(connection: sqlite3.Connection, session_id: str) -> int:
    row = connection.execute(
        "SELECT COUNT(*) FROM entries WHERE session_id=?", (session_id,)
    ).fetchone()
    if row is None or type(row[0]) is not int:
        raise IntegrityError("sqlite_entries")
    return row[0]


def _guard_size(connection: sqlite3.Connection, limits: StorageLimits) -> None:
    page_size = connection.execute("PRAGMA page_size").fetchone()
    page_count = connection.execute("PRAGMA page_count").fetchone()
    if (
        page_size is None
        or page_count is None
        or type(page_size[0]) is not int
        or type(page_count[0]) is not int
    ):
        raise IntegrityError("sqlite_pages")
    if page_size[0] * page_count[0] > limits.max_index_bytes:
        raise StoreError("sqlite_index_limit")


def parse_time(value: object) -> datetime:
    if not isinstance(value, str):
        raise IntegrityError("sqlite_time")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise IntegrityError("sqlite_time") from None
    if parsed.tzinfo is None:
        raise IntegrityError("sqlite_time")
    return parsed
