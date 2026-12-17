"""An append by a running turn renews its lease in the transaction that writes the entries."""

from contextlib import asynccontextmanager
from datetime import timedelta
from uuid import uuid4

import pytest
from postgres_support import database as database
from postgres_support import postgres_server as postgres_server
from psycopg import sql
from test_postgres_handle import handle
from test_postgres_leases import expire
from test_postgres_read_integrity import snapshot

from tether.stores.postgres import DatabaseRoot
from tether.stores.postgres.capture import Capture
from tether.stores.postgres.handle import TurnHandle
from tether.types.execution import CommitUnknown, EntryConflict, NewEntry
from tether.types.storage import LeaseLost, SessionInit, StorageLimits, StoreError

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def lease_row(h, session_id):
    async with h.pool.connection() as connection:
        cursor = await connection.execute(
            sql.SQL(
                "SELECT lease_until,clock_timestamp(),entry_count FROM {}.sessions "
                "WHERE owner=%s AND id=%s"
            ).format(sql.Identifier(h.schema)),
            (h.actor.id.encode(), session_id.encode()),
        )
        row = await cursor.fetchone()
    assert row is not None
    return row


async def shorten(h, session_id):
    """Leave a live lease with less than a full window, so a renewal is visible."""
    async with h.pool.connection() as connection:
        await connection.execute(
            sql.SQL(
                "UPDATE {}.sessions SET lease_until=clock_timestamp()+interval '10 seconds' "
                "WHERE owner=%s AND id=%s"
            ).format(sql.Identifier(h.schema)),
            (h.actor.id.encode(), session_id.encode()),
        )
    return (await lease_row(h, session_id))[0]


async def test_append_and_renewal_share_one_transaction(database):
    h = database
    log, token = await handle(h)
    window = timedelta(seconds=h.root.limits.lease_seconds)
    try:
        await shorten(h, token.session_id)
        _, before, _ = await lease_row(h, token.session_id)
        calls = len(h.calls)
        await log.append([NewEntry(kind="message", key="first")])
        assert len(h.calls) == calls + 1
        until, after, count = await lease_row(h, token.session_id)
        assert count == 1
        assert before + window <= until <= after + window
    finally:
        await log.aclose()


@pytest.mark.parametrize("values", [1, 0], ids=["existing-key", "empty"])
async def test_append_that_adds_nothing_still_renews(database, values):
    h = database
    log, token = await handle(h)
    entries = [NewEntry(kind="message", key="first")][:values]
    try:
        accepted = await log.append(entries)
        shortened = await shorten(h, token.session_id)
        before = await snapshot(h)
        calls = len(h.calls)
        assert await log.append(entries) == accepted
        assert len(h.calls) == calls + 1
        until, _, count = await lease_row(h, token.session_id)
        assert until > shortened
        assert count == values
        assert (await snapshot(h))[1:] == before[1:]
    finally:
        await log.aclose()


@pytest.mark.parametrize("loss", ["expired", "taken"])
async def test_lost_lease_writes_nothing_and_is_not_renewed(database, loss):
    h = database
    log, token = await handle(h)
    capture = Capture(h.root, h.actor)
    replacement = None
    await expire(h, token.session_id)
    if loss == "taken":
        replacement, _ = await capture.acquire(token.session_id, turn_id="replacement")
    before = await snapshot(h)
    with pytest.raises(LeaseLost):
        await log.append([NewEntry(kind="message", key="late")])
    assert await snapshot(h) == before
    await log.aclose()
    if replacement is not None:
        await capture.release(replacement)


async def test_lease_that_expires_during_the_append_is_not_revived(database, monkeypatch):
    h = database
    root = await DatabaseRoot.open(
        h.source, actor=h.actor, schema=h.schema, limits=StorageLimits(lease_seconds=0.2)
    )
    capture = Capture(root, h.actor)
    summary = await capture.create(SessionInit(), str(uuid4()))
    token, _ = await capture.acquire(summary.id, turn_id="job")
    index, prefix = await capture.load(token)
    log = TurnHandle(capture, token, index, prefix)
    original = capture.renew
    reached = []

    async def late(connection, frame, token):
        assert frame.lease_until is not None
        while True:
            cursor = await connection.execute("SELECT clock_timestamp()>%s", (frame.lease_until,))
            if await cursor.fetchone() == (True,):
                break
        reached.append(frame.projection.summary.entry_count)
        await original(connection, frame, token)

    before = await snapshot(h)
    monkeypatch.setattr(capture, "renew", late)
    try:
        with pytest.raises(LeaseLost):
            await log.append([NewEntry(kind="message", key="late")])
        assert reached == [1]
        assert await snapshot(h) == before
    finally:
        await log.aclose()
        assert await root.aclose()


@pytest.mark.parametrize("refusal", ["conflict", "bytes", "frontier", "growth"])
async def test_refused_append_does_not_renew(database, monkeypatch, refusal):
    h = database
    log, token = await handle(h)
    await log.append([NewEntry(kind="message", key="first")])
    value = NewEntry(kind="message", key="second")
    keyed = {}
    if refusal == "conflict":
        value = NewEntry(kind="message", key="first", facts={"value": 2})
    elif refusal == "bytes":
        size = h.root.limits.max_batch_bytes
        value = NewEntry(kind="message", facts={"value": "x" * size})
    elif refusal == "frontier":
        keyed = {"operation_key": "batch", "expected_frontier": 7}
    else:

        def refuse(*args):
            raise StoreError("fabricated_growth")

        monkeypatch.setattr(log._store, "growth", refuse)
    await shorten(h, token.session_id)
    before = await snapshot(h)
    with pytest.raises((EntryConflict, StoreError)):
        await log.append([value], **keyed)
    assert await snapshot(h) == before
    await log.aclose()


async def test_unknown_commit_outcome_stays_unknown(database):
    h = database
    failing = False

    @asynccontextmanager
    async def source(actor, session_id):
        async with h.source(actor, session_id) as connection:
            yield connection
        if failing:
            raise OSError("fabricated_release_failure")

    root = await DatabaseRoot.open(source, actor=h.actor, schema=h.schema)
    log, token = await handle(h, root)
    try:
        failing = True
        with pytest.raises(CommitUnknown, match="database_release_unknown"):
            await log.append([NewEntry(kind="message", key="accepted")])
        failing = False
        assert log.entries == ()
        with pytest.raises(CommitUnknown, match="turn_requires_reopen"):
            await log.append([])
        rebuilt = await Capture(h.root, h.actor).reconstruct(token)
        assert [entry.key for entry in rebuilt.entries] == ["accepted"]
    finally:
        await log.aclose()
        assert await root.aclose()


async def test_staging_that_outlasts_the_window_rechecks_the_lease(database, monkeypatch):
    h = database
    log, token = await handle(h)
    original = log._store.commit
    replacements = []

    async def slow(*args, **kwargs):
        result = await original(*args, **kwargs)
        await expire(h, token.session_id)
        replacements.append(
            (await Capture(h.root, h.actor).acquire(token.session_id, turn_id="replacement"))[0]
        )
        # Locally, the renewed window has already passed when staging ends.
        passed = h.root.limits.model_copy(update={"lease_seconds": 0})
        monkeypatch.setattr(h.root, "limits", passed)
        return result

    monkeypatch.setattr(log._store, "commit", slow)
    try:
        with pytest.raises(LeaseLost):
            await log.append([NewEntry(kind="message", key="accepted")])
        assert log.entries == ()
    finally:
        monkeypatch.undo()
        await log.aclose()
        await Capture(h.root, h.actor).release(replacements[0])
