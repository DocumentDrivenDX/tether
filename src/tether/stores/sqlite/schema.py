"""Private SQLite schema. A later file version is refused; this package does not migrate it."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Literal

from tether.types.storage import IntegrityError, StoreError

from .private import opening

SCHEMA_VERSION = 1
_TABLES = frozenset({"schema_meta", "sessions", "entries", "changes", "leases"})
_TABLE_COLUMNS: dict[str, tuple[tuple[str, int], ...]] = {
    "schema_meta": (("id", 1), ("version", 0)),
    "sessions": (
        ("id", 1),
        ("owner", 0),
        ("ref", 0),
        ("created_at", 0),
        ("init_json", 0),
        ("summary_json", 0),
    ),
    "entries": (("session_id", 1), ("idx", 2), ("payload", 0)),
    "changes": (("owner", 1), ("seq", 2), ("session_id", 0), ("payload", 0)),
    "leases": (
        ("session_id", 1),
        ("owner", 0),
        ("turn_id", 0),
        ("token", 0),
        ("generation", 0),
        ("expires_at", 0),
    ),
}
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
    with opening(path):  # first: a parent another thread is still making cannot be searched
        if path.exists() and not path.is_file():
            raise StoreError("sqlite_path_is_directory")
        connection = sqlite3.connect(path, timeout=busy_seconds, isolation_level=None)
        try:
            _configure(connection, write=write, synchronous=synchronous, max_pages=max_pages)
            # A read makes SQLite create -wal and -shm now, while other openers are held.
            connection.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        except BaseException:
            connection.close()
            raise
    return connection


def ensure(connection: sqlite3.Connection) -> None:
    rows = connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    names = {row[0] for row in rows}
    if not names:
        total = connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
        if total is None or total[0] != 0:
            raise IntegrityError("sqlite_schema_mismatch")
        for statement in _DDL:
            connection.execute(statement)
        connection.execute("INSERT INTO schema_meta (id, version) VALUES (1, ?)", (SCHEMA_VERSION,))
        return
    version = _version(connection, names)
    if version > SCHEMA_VERSION:
        raise IntegrityError("sqlite_schema_too_new")
    if version != SCHEMA_VERSION or not names >= _TABLES:
        raise IntegrityError("sqlite_schema_mismatch")
    for table, expected in _TABLE_COLUMNS.items():
        _verify_table(connection, table, expected)
    _verify_unique(connection, "sessions", ("owner", "ref"))


def _version(connection: sqlite3.Connection, names: set[object]) -> int:
    if "schema_meta" not in names:
        raise IntegrityError("sqlite_schema_mismatch")
    _verify_table(connection, "schema_meta", _TABLE_COLUMNS["schema_meta"])
    rows = connection.execute("SELECT id, version FROM schema_meta").fetchall()
    if len(rows) != 1 or rows[0][0] != 1 or type(rows[0][1]) is not int:
        raise IntegrityError("sqlite_schema_mismatch")
    return rows[0][1]


def _verify_table(
    connection: sqlite3.Connection, table: str, expected: tuple[tuple[str, int], ...]
) -> None:
    rows = connection.execute(f"PRAGMA table_info({table})").fetchall()
    actual = tuple((row[1], row[5]) for row in rows)
    if actual != expected:
        raise IntegrityError("sqlite_schema_mismatch")


def _verify_unique(connection: sqlite3.Connection, table: str, columns: tuple[str, ...]) -> None:
    indexes = connection.execute(f"PRAGMA index_list({table})").fetchall()
    for index in indexes:
        if index[2] != 1:
            continue
        name = index[1]
        if not isinstance(name, str):
            continue
        escaped = name.replace('"', '""')
        info = connection.execute(f'PRAGMA index_info("{escaped}")').fetchall()
        if tuple(row[2] for row in info) == columns:
            return
    raise IntegrityError("sqlite_schema_mismatch")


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
