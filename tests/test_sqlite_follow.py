"""In-process wake, clean shutdown, and client or CLI selection for SQLite."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from pathlib import Path

import pytest

from tether.cli.command import main
from tether.cli.demo import open_demo
from tether.stores.sqlite import SqliteStore
from tether.types.execution import NewEntry
from tether.types.storage import SessionInit, StorageLimits

pytestmark = pytest.mark.anyio
OWNER = "fabricated-owner"


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def test_an_in_process_sqlite_follower_is_woken_by_the_change_bus(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    store = await SqliteStore.open(path, limits=StorageLimits(change_poll_seconds=30))
    try:
        summary = await store.create(OWNER, SessionInit(title="fabricated"))
        store._waiting.clear()

        async def follow():
            async for change in store.changes(OWNER, since=await store.watermark(OWNER)):
                return change.entries[0].key
            raise AssertionError("feed_ended")

        task = asyncio.create_task(follow())
        await asyncio.wait_for(store._waiting.wait(), 2)
        async with store.turn(summary.id, OWNER, turn_id="bus") as handle:
            await handle.append([NewEntry(kind="message", key="woken", turn_id="bus")])
        assert await asyncio.wait_for(task, 1) == "woken"
    finally:
        assert await store.aclose()


async def test_sqlite_shutdown_leaves_no_thread_or_connection(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    store = await SqliteStore.open(path)
    assert await store.aclose()
    names = {thread.name for thread in threading.enumerate()}
    assert "tether-sqlite-writer" not in names
    assert not any(name.startswith("tether-sqlite-reader") for name in names)
    external = sqlite3.connect(path, timeout=0.2, isolation_level=None)
    external.execute("BEGIN EXCLUSIVE")
    external.execute("ROLLBACK")
    external.close()


async def test_the_client_selects_sqlite_and_keeps_history_in_jsonl(tmp_path: Path):
    async with open_demo(tmp_path, sqlite=True) as (host, actor, _tool):
        created = await host.client(actor).create(title="fabricated")
        assert host.store.capabilities.durability == "os"
        assert host.store.capabilities.lease == "cross_process"
    assert (tmp_path / "sessions.sqlite").is_file()
    assert (tmp_path / "history.jsonl").is_file()
    names = {thread.name for thread in threading.enumerate()}
    assert "tether-sqlite-writer" not in names
    store = await SqliteStore.open(tmp_path / "sessions.sqlite")
    try:
        view = await store.get(created.id, actor.id)
        assert view is not None
        assert view.summary.title == "fabricated"
    finally:
        assert await store.aclose()


def test_the_cli_can_list_a_sqlite_store(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    assert main(["--root", str(tmp_path), "--sqlite", "list"]) == 0
    assert capsys.readouterr().out == ""
    assert (tmp_path / "sessions.sqlite").is_file()


def test_sqlite_and_volatile_cannot_be_combined(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    assert main(["--root", str(tmp_path), "--sqlite", "--volatile", "list"]) == 1
    assert "sqlite_and_volatile" in capsys.readouterr().out
