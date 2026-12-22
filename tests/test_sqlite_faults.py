"""Busy, full, read-only, and unclear SQLite writes stay distinct errors."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TypedDict, cast

import pytest

from tether.stores.sqlite import SqliteStore
from tether.stores.sqlite import errors as sqlite_errors
from tether.types.execution import CommitUnknown, EntryConflict, NewEntry, WorkerOutstanding
from tether.types.storage import (
    IntegrityError,
    LeaseLost,
    RootBusy,
    SessionArchive,
    SessionClosed,
    SessionInit,
    SessionPatch,
    SessionQuery,
    SessionState,
    StorageLimits,
    StoreError,
    TurnInProgress,
)

pytestmark = pytest.mark.anyio
OWNER = "fabricated-owner"


@pytest.fixture
def anyio_backend():
    return "asyncio"


class _LimitOverrides(TypedDict, total=False):
    io_seconds: float
    shutdown_seconds: float
    lease_seconds: float


def _limits(**values: float) -> StorageLimits:
    return StorageLimits(change_poll_seconds=0.25, **cast(_LimitOverrides, values))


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

            def _wait_for_gate() -> None:
                gate.wait(2)

            store._before_commit = _wait_for_gate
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


async def test_sqlite_fences_expired_append_and_heartbeat_with_in_transaction_clock(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    store = await SqliteStore.open(
        path,
        busy_seconds=1.0,
        limits=_limits(lease_seconds=1.0, io_seconds=3.0),
        clock=lambda: now[0],
    )
    try:
        summary = await store.create(OWNER, SessionInit(title="fence"))
        async with store.turn(summary.id, OWNER, turn_id="t1") as handle:
            store._before_commit = lambda: now.__setitem__(0, now[0] + timedelta(seconds=2))
            with pytest.raises(LeaseLost):
                await handle.append([NewEntry(kind="message", key="late", turn_id="t1")])
            store._before_commit = None
        assert (await store.entries(summary.id, OWNER, start=0, limit=10)).items == ()

        locked, release = threading.Event(), threading.Event()

        def hold_lock() -> None:
            conn = sqlite3.connect(path, timeout=0.1, isolation_level=None)
            conn.execute("BEGIN EXCLUSIVE")
            locked.set()
            release.wait(2.0)
            conn.execute("ROLLBACK")
            conn.close()

        async with store.turn(summary.id, OWNER, turn_id="t2") as handle:
            holder = threading.Thread(target=hold_lock)
            holder.start()
            locked.wait(2.0)
            hb_task = asyncio.create_task(handle.heartbeat())
            await asyncio.sleep(0)
            now[0] = now[0] + timedelta(seconds=2)
            release.set()
            with pytest.raises(LeaseLost):
                await hb_task
            holder.join(2.0)
    finally:
        assert await store.aclose()


async def test_sqlite_recover_clamps_future_clock_and_refuses_busy_worker(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    store = await SqliteStore.open(path, limits=_limits(lease_seconds=5.0), clock=lambda: now[0])
    try:
        summary = await store.create(OWNER, SessionInit(title="live"))
        async with store.turn(summary.id, OWNER, turn_id="active") as handle:
            await handle.append([NewEntry(kind="turn_started", turn_id="active")])
            assert await store.recover(now=now[0] + timedelta(hours=1)) == ()
            await handle.append([NewEntry(kind="message", key="still-live", turn_id="active")])
            now[0] = now[0] + timedelta(seconds=10)
            worker = asyncio.get_running_loop().create_future()
            store.workers.retain(summary.id, worker)
            try:
                with pytest.raises(WorkerOutstanding):
                    await store.recover(now=now[0])
            finally:
                worker.set_result(None)
                await asyncio.sleep(0)
            recovered = await store.recover(now=now[0])
            assert [(r.session_id, r.turn_id) for r in recovered] == [(summary.id, "active")]
    finally:
        assert await store.aclose()


async def test_sqlite_recover_skips_busy_session_and_recovers_others(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    store = await SqliteStore.open(path, limits=_limits(lease_seconds=5.0), clock=lambda: now[0])
    try:
        busy_session = await store.create(OWNER, SessionInit(title="busy"))
        free_session = await store.create(OWNER, SessionInit(title="free"))
        async with (
            store.turn(busy_session.id, OWNER, turn_id="busy-turn") as busy,
            store.turn(free_session.id, OWNER, turn_id="free-turn") as free,
        ):
            await busy.append([NewEntry(kind="turn_started", turn_id="busy-turn")])
            await free.append([NewEntry(kind="turn_started", turn_id="free-turn")])
            now[0] = now[0] + timedelta(seconds=10)
            worker = asyncio.get_running_loop().create_future()
            store.workers.retain(busy_session.id, worker)
            try:
                recovered = await store.recover(now=now[0])
            finally:
                worker.set_result(None)
                await asyncio.sleep(0)
            assert [(turn.session_id, turn.turn_id) for turn in recovered] == [
                (free_session.id, "free-turn")
            ]
            later = await store.recover(now=now[0])
            assert [(turn.session_id, turn.turn_id) for turn in later] == [
                (busy_session.id, "busy-turn")
            ]
    finally:
        assert await store.aclose()


async def test_queued_sqlite_write_does_not_execute_after_commit_unknown(tmp_path: Path):
    mapped = sqlite_errors.map_error(
        sqlite3.OperationalError("database is locked"), write=True, rolled_back=False
    )
    assert isinstance(mapped, CommitUnknown)
    path = tmp_path / "sessions.sqlite"
    store = await SqliteStore.open(
        path, busy_seconds=0.05, limits=_limits(io_seconds=0.15, shutdown_seconds=2.0)
    )
    loop = asyncio.get_running_loop()
    entered, gate = asyncio.Event(), threading.Event()
    await store.create(OWNER, SessionInit(title="initial"))

    def block_first() -> None:
        loop.call_soon_threadsafe(entered.set)
        gate.wait(3.0)

    try:
        store._before_commit = block_first
        first = asyncio.create_task(store.create(OWNER, SessionInit(title="inflight")))
        await asyncio.wait_for(entered.wait(), 2.0)
        store._before_commit = None
        second = asyncio.create_task(store.create(OWNER, SessionInit(title="queued")))
        results = await asyncio.gather(first, second, return_exceptions=True)
        assert all(isinstance(err, CommitUnknown) for err in results)
        assert store._threads.poisoned
    finally:
        gate.set()
        assert await store.aclose()

    reopened = await SqliteStore.open(path)
    try:
        titles = {s.title for s in (await reopened.list(SessionQuery(owner=OWNER))).items}
        assert "queued" not in titles
        assert "initial" in titles
    finally:
        assert await reopened.aclose()


async def test_sqlite_aclose_retry_and_cancelled_open_drain_all_threads(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    store = await SqliteStore.open(
        path, busy_seconds=0.05, limits=_limits(io_seconds=2.0, shutdown_seconds=0.05)
    )
    summary = await store.create(OWNER, SessionInit(title="drain"))
    loop = asyncio.get_running_loop()
    entered, release = asyncio.Event(), threading.Event()

    def block_commit() -> None:
        loop.call_soon_threadsafe(entered.set)
        release.wait(2.0)

    async def slow_write() -> None:
        async with store.turn(summary.id, OWNER, turn_id="slow") as handle:
            store._before_commit = block_commit
            await handle.append([NewEntry(kind="message", key="m1", turn_id="slow")])

    task = asyncio.create_task(slow_write())
    await asyncio.wait_for(entered.wait(), 2.0)
    assert await store.aclose() is False
    release.set()
    await asyncio.gather(task, return_exceptions=True)
    assert await store.aclose() is True
    assert not [t for t in threading.enumerate() if t.name.startswith("tether-sqlite-")]

    locked, unlock = threading.Event(), threading.Event()

    def hold_db() -> None:
        conn = sqlite3.connect(path, timeout=0.1, isolation_level=None)
        conn.execute("BEGIN EXCLUSIVE")
        locked.set()
        unlock.wait(2.0)
        conn.execute("ROLLBACK")
        conn.close()

    holder = threading.Thread(target=hold_db)
    holder.start()
    locked.wait(2.0)
    opening = asyncio.create_task(
        SqliteStore.open(
            path, busy_seconds=1.5, limits=_limits(io_seconds=2.0, shutdown_seconds=0.05)
        )
    )
    await asyncio.sleep(0.05)
    opening.cancel()
    with pytest.raises(asyncio.CancelledError):
        await opening
    unlock.set()
    holder.join(2.0)
    assert not [t for t in threading.enumerate() if t.name.startswith("tether-sqlite-")]


async def test_sqlite_refuses_drifted_schema_and_corrupt_file(tmp_path: Path):
    drifted = tmp_path / "drifted.sqlite"
    with sqlite3.connect(drifted) as conn:
        conn.execute("CREATE TABLE schema_meta (id INTEGER, version INTEGER)")
        conn.execute("INSERT INTO schema_meta VALUES (1, 1)")
        conn.execute(
            "CREATE TABLE sessions "
            "(id TEXT, owner TEXT, ref TEXT, created_at TEXT, init_json TEXT, summary_json TEXT)"
        )
        conn.execute("CREATE TABLE entries (session_id TEXT, idx INTEGER, payload TEXT)")
        conn.execute(
            "CREATE TABLE changes (owner TEXT, seq INTEGER, session_id TEXT, payload TEXT)"
        )
        conn.execute(
            "CREATE TABLE leases ("
            "session_id TEXT, owner TEXT, turn_id TEXT, token TEXT, "
            "generation INTEGER, expires_at TEXT)"
        )
    with pytest.raises(IntegrityError, match="sqlite_schema_mismatch"):
        await SqliteStore.open(drifted)

    corrupt = tmp_path / "corrupt.sqlite"
    corrupt.write_bytes(b"not a sqlite database")
    with pytest.raises(IntegrityError, match="sqlite_corrupt"):
        await SqliteStore.open(corrupt)


async def _fail_turn_while_locked(
    store: SqliteStore, session_id: str, ext: sqlite3.Connection
) -> None:
    async with store.turn(session_id, OWNER, turn_id="fail") as handle:
        await handle.append([NewEntry(kind="turn_started", turn_id="fail")])
        ext.execute("BEGIN EXCLUSIVE")
        raise RuntimeError("caller_primary_error")


async def _assert_receipt_frontier(
    store: SqliteStore, session_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_release = store._release
    fired = False

    async def racing_release(sid: str, owner: str, token: str) -> None:
        nonlocal fired
        await original_release(sid, owner, token)
        if not fired:
            fired = True
            await store.update_with_receipt(sid, owner, SessionPatch(title="Later"))

    monkeypatch.setattr(store, "_release", racing_release)
    first = await store.update_with_receipt(session_id, OWNER, SessionPatch(title="First"))
    assert first.summary.title == "First"
    latest = await store.get(session_id, OWNER)
    assert latest is not None
    assert latest.summary.title == "Later"
    monkeypatch.setattr(store, "_release", original_release)


async def test_sqlite_empty_patch_receipt_frontier_and_turn_release(tmp_path: Path, monkeypatch):
    path = tmp_path / "sessions.sqlite"
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    store = await SqliteStore.open(
        path,
        busy_seconds=0.05,
        limits=_limits(lease_seconds=1.0, io_seconds=2.0),
        clock=lambda: now[0],
    )
    try:
        summary = await store.create(OWNER, SessionInit(title="orig"))
        async with store.turn(summary.id, OWNER, turn_id="live") as handle:
            await handle.append([NewEntry(kind="turn_started", turn_id="live")])
            with pytest.raises(TurnInProgress):
                await store.update_with_receipt(summary.id, OWNER, SessionPatch())
            now[0] = now[0] + timedelta(seconds=2)
            recovered = await store.update_with_receipt(summary.id, OWNER, SessionPatch())
            assert recovered.disposition == "noop"
            assert recovered.summary.status == "interrupted"

        await _assert_receipt_frontier(store, summary.id, monkeypatch)

        ext = sqlite3.connect(path, timeout=0.05, isolation_level=None)
        try:
            with pytest.raises(RuntimeError, match="caller_primary_error"):
                await _fail_turn_while_locked(store, summary.id, ext)
        finally:
            ext.execute("ROLLBACK")
            ext.close()
        now[0] = now[0] + timedelta(seconds=2)

        async with store.turn(summary.id, OWNER, turn_id="close") as handle:
            await handle.append([NewEntry(kind="session", facts={"event": "closed"})])
        with pytest.raises(SessionClosed):
            await store.update_with_receipt(summary.id, OWNER, SessionPatch())
    finally:
        assert await store.aclose()


async def test_sqlite_feed_hole_closed_feed_owner_list_and_restore_conflict(tmp_path: Path):
    path = tmp_path / "sessions.sqlite"
    store = await SqliteStore.open(path, limits=StorageLimits(change_poll_seconds=30.0))
    try:
        mine = await store.create(OWNER, SessionInit(title="mine"))
        await store.create("other-owner", SessionInit(title="theirs"))
        async with store.turn(mine.id, OWNER, turn_id="t") as handle:
            await handle.append([NewEntry(kind="message", key="m1")])
            await handle.append([NewEntry(kind="message", key="m2")])
        archive = SessionArchive(
            state=SessionState(id=mine.id, owner="other-owner"),
            init=SessionInit(title="conflict"),
            entries=(),
        )
        with pytest.raises(EntryConflict, match="archive_restore_conflict"):
            await store.restore(archive, created_at=mine.created_at)

        with sqlite3.connect(path) as conn:
            conn.execute("UPDATE sessions SET summary_json='bad' WHERE owner='other-owner'")
        listed = await store.list(SessionQuery(owner=OWNER))
        assert [item.id for item in listed.items] == [mine.id]

        with sqlite3.connect(path) as conn:
            conn.execute("DELETE FROM changes WHERE owner=? AND seq=2", (OWNER,))
        feed = store.changes(OWNER, since=0)
        try:
            with pytest.raises(IntegrityError, match="change_sequence_integrity"):
                await anext(feed)
        finally:
            await feed.aclose()

        waiting_feed = store.changes(OWNER, since=await store.watermark(OWNER))
        store._waiting.clear()
        reader = asyncio.create_task(anext(waiting_feed))
        await asyncio.wait_for(store._waiting.wait(), 2.0)
        assert await store.aclose()
        with pytest.raises(StoreError, match="sqlite_closed"):
            await asyncio.wait_for(reader, 2.0)
        await waiting_feed.aclose()
    finally:
        assert await store.aclose()
