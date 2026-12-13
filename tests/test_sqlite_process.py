"""Two processes share one SQLite file: one lease, and a kill during a write."""

from __future__ import annotations

import asyncio
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from process_lifetime_controls import OwnedProcess, RetainedCleanup

from tether.stores.sqlite import SqliteStore
from tether.types.execution import NewEntry
from tether.types.storage import SessionInit

pytestmark = pytest.mark.anyio
OWNER = "fabricated-owner"


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def _session(path: Path) -> str:
    store = await SqliteStore.open(path)
    try:
        summary = await store.create(OWNER, SessionInit(title="fabricated"))
        return summary.id
    finally:
        assert await store.aclose()


async def _spawn(path: Path, session_id: str, role: str, cleanup: RetainedCleanup) -> OwnedProcess:
    child = await OwnedProcess.spawn(
        sys.executable,
        "-u",
        str(Path(__file__).with_name("sqlite_process.py")),
        str(path),
        session_id,
        role,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    cleanup.add(child.close)
    return child


def _expiry(path: Path) -> str:
    with sqlite3.connect(path) as connection:
        row = connection.execute("SELECT expires_at FROM leases").fetchone()
    assert row is not None
    return str(row[0])


async def test_two_processes_compete_for_one_sqlite_lease(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    session_id = await _session(path)
    async with RetainedCleanup() as cleanup:
        first = await _spawn(path, session_id, "lease", cleanup)
        second = await _spawn(path, session_id, "lease", cleanup)
        left, right = await asyncio.gather(first.event(), second.event())
        assert {left["event"], right["event"]} == {"held", "refused"}
        holder, rival = (first, second) if left["event"] == "held" else (second, first)
        before = _expiry(path)
        await holder.send_json({"op": "heartbeat"})
        beat = await holder.event()
        assert beat["event"] == "heartbeat"
        assert _expiry(path) > before
        await rival.send_json({"op": "retry"})
        again = await rival.event()
        assert again["event"] == "refused"
        await rival.send_json({"op": "quit"})
        await holder.send_json({"op": "release"})
        released = await holder.event()
        assert released["event"] == "released"
        assert await holder.wait() == 0
        assert await rival.wait() == 0


async def test_a_killed_sqlite_writer_keeps_only_commits_that_returned(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    session_id = await _session(path)
    committed: list[str] = []
    async with RetainedCleanup() as cleanup:
        child = await _spawn(path, session_id, "writer", cleanup)
        for _ in range(3):
            event = await child.event()
            assert event["event"] == "committed"
            committed.append(event["key"])
        holding = await child.event()
        assert holding == {"event": "holding", "key": "inflight"}
        await child.close()
        assert child.returncode is not None
        assert child.returncode < 0
    assert committed == ["alpha", "beta", "gamma"]
    future = datetime.now(UTC) + timedelta(hours=1)
    store = await SqliteStore.open(path, clock=lambda: future)
    try:
        page = await store.entries(session_id, OWNER, start=0, limit=20)
        assert [item.key for item in page.items] == ["start", "alpha", "beta", "gamma"]
        assert [item.index for item in page.items] == [0, 1, 2, 3]
        await store.recover(now=future)
        async with store.turn(session_id, OWNER, turn_id="after") as handle:
            await handle.append([NewEntry(kind="message", key="after", turn_id="after")])
        page = await store.entries(session_id, OWNER, start=0, limit=20)
        assert any(item.key == "after" for item in page.items)
        assert all(item.key != "inflight" for item in page.items)
    finally:
        assert await store.aclose()


async def test_another_process_sees_a_sqlite_commit_by_polling(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    session_id = await _session(path)
    async with RetainedCleanup() as cleanup:
        child = await _spawn(path, session_id, "follow", cleanup)
        ready = await child.event()
        assert ready["event"] == "following"
        store = await SqliteStore.open(path)
        try:
            async with store.turn(session_id, OWNER, turn_id="visible") as handle:
                await handle.append([NewEntry(kind="message", key="visible", turn_id="visible")])
        finally:
            assert await store.aclose()
        seen = await child.event()
        assert seen["event"] == "change"
        assert seen["key"] == "visible"
        assert await child.wait() == 0


async def test_a_newer_sqlite_schema_is_refused_by_another_process(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    await _session(path)
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE schema_meta SET version = 2")
    async with RetainedCleanup() as cleanup:
        child = await _spawn(path, "-", "open", cleanup)
        event = await child.event()
        assert event["event"] == "refused"
        assert event["error"] == "IntegrityError"
        assert event["message"] == "sqlite_schema_too_new"
        assert await child.wait() == 0


async def test_two_processes_share_sqlite_settings_and_history(tmp_path: Path):
    async with RetainedCleanup() as cleanup:
        first = await _spawn(tmp_path, "-", "host-first", cleanup)
        ready = await first.event()
        assert ready["event"] == "ready"
        second = await _spawn(tmp_path, "-", "host-second", cleanup)
        await second.send_json({"ref": ready["ref"]})
        shared = await second.event()
        assert shared["event"] == "shared"
        assert shared["read_status"] == "ready"
        assert shared["read_text"] == "hello-from-first"
        assert shared["ref2_key"] == "msg-2"
        await first.send_json({"op": "quit"})
        assert await second.wait() == 0
        assert await first.wait() == 0
