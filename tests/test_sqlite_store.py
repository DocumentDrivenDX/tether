"""SQLite live store against the shared suite, plus the file's own durability choices."""

import sqlite3
from contextlib import asynccontextmanager

import pytest
from functional_watchdog import MAX_FUNCTIONAL_WATCHDOG_MS

from tether.stores.sqlite import SqliteStore
from tether.testing.conformance import LiveStoreFixture, live_store_suite
from tether.types.execution import Actor
from tether.types.storage import StorageLimits

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def test_sqlite_passes_the_live_store_suite(tmp_path):
    path = tmp_path / "sessions.sqlite"

    @asynccontextmanager
    async def factory():
        store = await SqliteStore.open(path)
        try:
            yield LiveStoreFixture(
                store, Actor(id="fabricated-owner"), Actor(id="fabricated-other")
            )
        finally:
            assert await store.aclose()

    report = await live_store_suite(factory, timeout_seconds=MAX_FUNCTIONAL_WATCHDOG_MS / 1000.0)
    assert "durable_reopen" in report.checks
    assert "mutation_receipts" in report.checks
    assert report.capabilities["durability"] == "os"
    assert report.capabilities["lease"] == "cross_process"
    assert report.capabilities["fencing"] is True


async def test_sqlite_opens_in_wal_and_can_trade_durability_for_speed(tmp_path):
    path = tmp_path / "sessions.sqlite"
    store = await SqliteStore.open(path)
    assert store.capabilities.durability == "os"
    assert await store.aclose()
    with sqlite3.connect(path) as connection:
        mode = connection.execute("PRAGMA journal_mode").fetchone()
    assert mode is not None
    assert mode[0] == "wal"
    faster = await SqliteStore.open(
        path, synchronous="NORMAL", limits=StorageLimits(change_poll_seconds=0.25)
    )
    assert faster.capabilities.durability == "process"
    assert await faster.aclose()
