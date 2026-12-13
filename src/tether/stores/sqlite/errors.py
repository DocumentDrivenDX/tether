"""SQLite failures become store errors. A commit that cannot be rolled back stays unknown."""

from __future__ import annotations

import sqlite3

from tether.types.execution import CommitUnknown, EntryConflict, ExecutionDenied
from tether.types.storage import IntegrityError, RootBusy, StoreError


def map_error(error: Exception, *, write: bool, rolled_back: bool) -> Exception:
    if isinstance(error, (StoreError, EntryConflict, CommitUnknown, ExecutionDenied, ValueError)):
        return error
    if isinstance(error, sqlite3.Error):
        return _sqlite(error, write=write, rolled_back=rolled_back)
    return error


def _sqlite(error: sqlite3.Error, *, write: bool, rolled_back: bool) -> Exception:
    if write and not rolled_back:
        return CommitUnknown("sqlite_commit_unknown")
    if isinstance(error, sqlite3.IntegrityError):
        return IntegrityError("sqlite_constraint")
    text = str(error).lower()
    if "readonly" in text or "read-only" in text:
        return StoreError("sqlite_read_only")
    if "full" in text:
        return StoreError("sqlite_disk_full")
    if "locked" in text or "busy" in text:
        return RootBusy("sqlite_busy")
    corrupt = (
        type(error) is sqlite3.DatabaseError or "not a database" in text or "malformed" in text
    )
    return IntegrityError("sqlite_corrupt") if corrupt else StoreError("sqlite_unavailable")
