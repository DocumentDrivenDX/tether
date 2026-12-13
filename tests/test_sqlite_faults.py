"""Busy, full, read-only, and unclear SQLite writes stay distinct errors."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from tether.stores.sqlite import SqliteStore
from tether.types.execution import CommitUnknown, NewEntry
from tether.types.storage import RootBusy, SessionInit, StorageLimits, StoreError

pytestmark = pytest.mark.anyio
OWNER = "fabricated-owner"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _limits(**values: float) -> StorageLimits:
    return StorageLimits(change_poll_seconds=0.25, **values)


async def test_sqlite_busy_is_a_clear_error_and_the_store_still_writes(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    store = await SqliteStore.open(path, busy_seconds=0.2, limits=_limits(io_seconds=2))
    external = sqlite3.connect(path, timeout=0.2, isolation_level=None)
    try:
        external.execute("BEGIN EXCLUSIVE")
        with pytest.raises(RootBusy) as caught:
            await store.create(OWNER, SessionInit(title="fabricated"))
        assert str(caught.value) == "sqlite_busy"
        external.execute("ROLLBACK")
        summary = await store.create(OWNER, SessionInit(title="fabricated"))
        assert summary.title == "fabricated"
    finally:
        external.close()
        assert await store.aclose()


async def test_sqlite_disk_full_is_a_clear_error(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    store = await SqliteStore.open(path)
    summary = await store.create(OWNER, SessionInit(title="fabricated"))
    assert await store.aclose()
    with sqlite3.connect(path) as connection:
        row = connection.execute("PRAGMA page_count").fetchone()
    assert row is not None
    capped = await SqliteStore.open(path, max_pages=int(row[0]))
    try:
        with pytest.raises(StoreError) as caught:
            async with capped.turn(summary.id, OWNER, turn_id="full") as handle:
                await handle.append([_bulky("full")])
        assert str(caught.value) == "sqlite_disk_full"
        assert await capped.get(summary.id, OWNER) is not None
    finally:
        assert await capped.aclose()


async def test_a_read_only_sqlite_file_is_a_clear_error(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    store = await SqliteStore.open(path)
    await store.create(OWNER, SessionInit(title="fabricated"))
    assert await store.aclose()
    path.chmod(0o444)
    opened = await SqliteStore.open(path)
    try:
        with pytest.raises(StoreError) as caught:
            await opened.create(OWNER, SessionInit(title="again"))
        assert str(caught.value) == "sqlite_read_only"
    finally:
        await opened.aclose()
        path.chmod(0o644)


async def test_a_timed_out_sqlite_write_is_an_unclear_effect(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    limits = _limits(io_seconds=0.3, shutdown_seconds=3)
    store = await SqliteStore.open(path, busy_seconds=0.05, limits=limits)
    gate = threading.Event()
    summary = await store.create(OWNER, SessionInit(title="fabricated"))
    try:
        async with store.turn(summary.id, OWNER, turn_id="late") as handle:
            store._before_commit = lambda: gate.wait(2)
            with pytest.raises(CommitUnknown) as caught:
                await handle.append([NewEntry(kind="message", key="late", turn_id="late")])
        assert str(caught.value) == "sqlite_commit_unknown"
        with pytest.raises(StoreError) as sealed:
            await store.get(summary.id, OWNER)
        assert str(sealed.value) == "store_requires_reopen"
    finally:
        gate.set()
        await store.aclose()
    reopened = await SqliteStore.open(path)
    try:
        page = await reopened.entries(summary.id, OWNER, start=0, limit=10)
        assert any(item.key == "late" for item in page.items)
    finally:
        assert await reopened.aclose()


def _bulky(turn_id: str) -> NewEntry:
    return NewEntry(kind="message", key="full", turn_id=turn_id, facts={"body": "x" * 200_000})
