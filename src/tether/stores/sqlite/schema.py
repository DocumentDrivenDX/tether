"""Private SQLite schema. A later file version is refused; this package does not migrate it."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Literal

from tether.types.storage import IntegrityError, StoreError

SCHEMA_VERSION = 1
_TABLES = frozenset({"schema_meta", "sessions", "entries", "changes", "leases"})
_DDL = (
    """CREATE TABLE schema_meta (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        version INTEGER NOT NULL
    )""",
    """CREATE TABLE sessions (
        id TEXT PRIMARY KEY,
        owner TEXT NOT NULL,
        ref TEXT,
        created_at TEXT NOT NULL,
        init_json TEXT NOT NULL,
        summary_json TEXT NOT NULL,
        UNIQUE (owner, ref)
    )""",
    "CREATE INDEX sessions_owner ON sessions(owner)",
    """CREATE TABLE entries (
        session_id TEXT NOT NULL REFERENCES sessions(id),
        idx INTEGER NOT NULL,
        payload TEXT NOT NULL,
        PRIMARY KEY (session_id, idx)
    )""",
    """CREATE TABLE changes (
        owner TEXT NOT NULL,
        seq INTEGER NOT NULL,
        session_id TEXT NOT NULL,
        payload TEXT NOT NULL,
        PRIMARY KEY (owner, seq)
    )""",
    """CREATE TABLE leases (
        session_id TEXT PRIMARY KEY REFERENCES sessions(id),
        owner TEXT NOT NULL,
        turn_id TEXT NOT NULL,
        token TEXT NOT NULL,
        generation INTEGER NOT NULL,
        expires_at TEXT NOT NULL
    )""",
)


def connect(
    path: Path,
    *,
    write: bool,
    synchronous: Literal["FULL", "NORMAL"],
    busy_seconds: float,
    max_pages: int | None,
) -> sqlite3.Connection:
    if path.exists() and not path.is_file():
        raise StoreError("sqlite_path_is_directory")
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=busy_seconds, isolation_level=None)
    try:
        _configure(connection, write=write, synchronous=synchronous, max_pages=max_pages)
    except BaseException:
        connection.close()
        raise
    return connection


def ensure(connection: sqlite3.Connection) -> None:
    rows = connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    names = {row[0] for row in rows}
    if not names:
        for statement in _DDL:
            connection.execute(statement)
        connection.execute("INSERT INTO schema_meta (id, version) VALUES (1, ?)", (SCHEMA_VERSION,))
        return
    version = _version(connection, names)
    if version > SCHEMA_VERSION:
        raise IntegrityError("sqlite_schema_too_new")
    if version != SCHEMA_VERSION or not names >= _TABLES:
        raise IntegrityError("sqlite_schema_mismatch")


def _version(connection: sqlite3.Connection, names: set[object]) -> int:
    if "schema_meta" not in names:
        raise IntegrityError("sqlite_schema_mismatch")
    row = connection.execute("SELECT version FROM schema_meta WHERE id=1").fetchone()
    if row is None or type(row[0]) is not int:
        raise IntegrityError("sqlite_schema_mismatch")
    return row[0]


def _configure(
    connection: sqlite3.Connection,
    *,
    write: bool,
    synchronous: Literal["FULL", "NORMAL"],
    max_pages: int | None,
) -> None:
    if write:
        mode = connection.execute("PRAGMA journal_mode=WAL").fetchone()
        if mode is None or mode[0] != "wal":
            raise StoreError("sqlite_wal_unavailable")
    if synchronous == "FULL":
        connection.execute("PRAGMA synchronous=FULL")
    else:
        connection.execute("PRAGMA synchronous=NORMAL")
    expected = 2 if synchronous == "FULL" else 1
    level = connection.execute("PRAGMA synchronous").fetchone()
    if level is None or level[0] != expected:
        raise StoreError("sqlite_synchronous_rejected")
    connection.execute("PRAGMA foreign_keys=ON")
    if not write:
        connection.execute("PRAGMA query_only=ON")
    if max_pages is not None:
        if type(max_pages) is not int or max_pages < 1:
            raise ValueError("sqlite_page_cap")
        connection.execute(f"PRAGMA max_page_count={max_pages}")
