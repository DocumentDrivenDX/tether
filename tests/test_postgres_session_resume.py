"""Fresh public SQL Client resumes original accepted phases and resolves unsafe unknowns."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from postgres_support import database as database
from postgres_support import postgres_server as postgres_server
from process_lifetime_controls import OwnedProcess, RetainedCleanup
from test_gated_execution import final, proposal
from test_postgres_processes import force_expiry
from test_resume_engine import build, triggered

from tether import Tether
from tether.models.testing import ScriptedModel
from tether.stores.postgres.capture import Capture
from tether.stores.postgres.store import PostgresSessionStore
from tether.types.reconciliation import Completed, Unknown
from tether.types.storage import SessionInit

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def interrupt(h, run, stage, monkeypatch, *, died=False):
    session = await h.store.create(h.actor.id, SessionInit(settings={"approval": "auto"}))
    original = Capture.commit
    fired = False

    async def crash(store, token, values, **kwargs):
        nonlocal fired
        if not fired and triggered(stage, values):
            fired = True
            if stage != "result":
                await original(store, token, values, **kwargs)
            raise RuntimeError("fabricated_process_loss")
        return await original(store, token, values, **kwargs)

    with monkeypatch.context() as scope:
        scope.setattr(Capture, "commit", crash)
        if died:

            async def held(*args):
                pass

            scope.setattr(Capture, "release", held)
        with pytest.raises(RuntimeError, match="fabricated_process_loss"):
            async with h.store.turn(session.id, h.actor.id, turn_id="original") as log:
                await run.engine.run_turn(h.actor, log, "Fabricated input", spec=run.spec)
    assert fired
    view = await h.store.get(session.id, h.actor.id)
    assert view is not None
    assert view.summary.resumable is not died
    return session.id


@pytest.mark.parametrize(
    ("stage", "safe", "effects"),
    [
        ("intent", False, 0),
        ("intent", True, 1),
        ("result", False, 1),
        ("result", True, 2),
    ],
)
async def test_sql_public_resume_and_manual_resolution_preserve_original_intents(
    database, limits, client_limits, monkeypatch, stage, safe, effects
):
    d = database
    factory = PostgresSessionStore(d.root, maintenance=d.actor)
    h = SimpleNamespace(
        store=factory.for_actor(d.actor),
        provider=d.history,
        actor=d.actor,
        limits=limits,
        engines=[],
    )
    run = build(h, safe=safe)
    sid = await interrupt(h, run, stage, monkeypatch)
    before = (await h.store.entries(sid, h.actor.id, start=0, limit=1000)).items
    assert await run.engine.aclose()
    fresh = build(h, safe=safe, tool=run.tool, model=run.model, spec=run.spec)
    async with Tether(
        engine=fresh.engine, store=factory, history=h.provider, limits=client_limits
    ) as app:
        client = app.client(h.actor)
        resumed = await client.resume(sid)
        assert (await resumed.result()).stop_reason == "final"
        assert len(run.tool.calls) == effects
        page = await client.entries(sid, start=0, limit=client_limits.max_page_size)
        assert page.next_start is None
        entries = page.items
        assert entries[: len(before)] == before
        intent = next(e for e in entries if e.key and e.key.startswith("intent:"))
        assert sum(e.key == intent.key for e in entries) == 1
        invocation = intent.facts["invocation_id"]
        assert isinstance(invocation, str)
        if safe:
            assert {inv for inv, _ in run.tool.calls} == {invocation}
            assert (await client.get(sid)).summary.unresolved_effect_count == 0
        else:
            assert (await client.get(sid)).summary.unresolved_effect_count == 1
            resolved = await client.resolve(sid, invocation, "completed", reason="operator_checked")
            assert resolved.unresolved_effect_count == 0
            assert (
                await client.resolve(sid, invocation, "completed", reason="operator_checked")
                == resolved
            )
        assert (await client.close(sid)).status == "closed"
    assert app.drained


async def test_two_processes_opening_a_dead_session_give_one_automatic_resume(
    database, postgres_server, limits, client_limits, monkeypatch
):
    d = database
    factory = PostgresSessionStore(d.root, maintenance=d.actor)
    h = SimpleNamespace(
        store=factory.for_actor(d.actor),
        provider=d.history,
        actor=d.actor,
        limits=limits,
        engines=[],
    )
    run = build(h, safe=True)
    sid = await interrupt(h, run, "result", monkeypatch, died=True)
    assert await run.engine.aclose()
    await force_expiry(d, SimpleNamespace(id=sid))
    config = {
        "connection": postgres_server.get_uri(),
        "schema": d.schema,
        "owner": d.actor.id,
        "session": sid,
        "limits": limits.model_dump(mode="json"),
        "client_limits": client_limits.model_dump(mode="json"),
    }
    reports: list[dict[str, object]] = []
    async with RetainedCleanup() as children:
        peers = []
        for _ in range(2):
            child = await OwnedProcess.spawn(
                sys.executable,
                "-u",
                str(Path(__file__).with_name("postgres_resume_process.py")),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            children.add(child.close)
            await child.send_json(config)
            peers.append(child)
        for child in peers:
            assert await child.event() == {"event": "ready"}
        reports += await asyncio.gather(*(child.command("open") for child in peers))
        for child in peers:
            assert await child.wait() == 0
    assert sorted((r["recovered"], r["tools"], r["models"]) for r in reports) == [
        (0, 0, 0),
        (1, 1, 1),
    ]
    view = await h.store.get(sid, d.actor.id)
    assert view is not None
    assert (view.summary.status, view.summary.turn_count) == ("idle", 2)


async def test_sql_public_resume_settles_an_unknown_effect_from_its_check(
    database, limits, client_limits, monkeypatch
):
    d = database
    factory = PostgresSessionStore(d.root, maintenance=d.actor)
    h = SimpleNamespace(
        store=factory.for_actor(d.actor),
        provider=d.history,
        actor=d.actor,
        limits=limits,
        engines=[],
    )
    run = build(h, safe=False)
    sid = await interrupt(h, run, "intent", monkeypatch)

    async def reconcile(ctx, args, invocation_id):
        return Completed(invocation_id=invocation_id, output="target shows the write")

    monkeypatch.setattr(run.tool, "reconcile", reconcile, raising=False)
    assert await run.engine.aclose()
    fresh = build(h, safe=False, tool=run.tool, model=run.model, spec=run.spec)
    async with Tether(
        engine=fresh.engine, store=factory, history=h.provider, limits=client_limits
    ) as app:
        client = app.client(h.actor)
        result = await (await client.resume(sid)).result()
        assert result.stop_reason == "final"
        assert not run.tool.calls
        assert (await client.get(sid)).summary.unresolved_effect_count == 0
    assert app.drained


async def lose_turn(h, run, sid, turn, monkeypatch):
    """Accept a new input, then lose the runner before it asks the model anything."""
    original = Capture.commit

    async def crash(store, token, values, **kwargs):
        result = await original(store, token, values, **kwargs)
        if any(e.kind == "turn_started" for e in values):
            raise RuntimeError("fabricated_process_loss")
        return result

    with monkeypatch.context() as scope:
        scope.setattr(Capture, "commit", crash)
        with pytest.raises(RuntimeError, match="fabricated_process_loss"):
            async with h.store.turn(sid, h.actor.id, turn_id=turn) as log:
                await run.engine.run_turn(h.actor, log, "Fabricated input", spec=run.spec)


async def test_takeover_after_an_incomplete_close_waits_for_real_evidence(
    database, postgres_server, limits, client_limits, monkeypatch, tmp_path
):
    d, target = database, tmp_path / "target"
    factory = PostgresSessionStore(d.root, maintenance=d.actor)
    h = SimpleNamespace(
        store=factory.for_actor(d.actor),
        provider=d.history,
        actor=d.actor,
        limits=limits,
        engines=[],
    )
    model = ScriptedModel([proposal(call_id="second"), final(), proposal(call_id="third"), final()])
    run = build(h, model=model)

    checks: list[tuple[str, str | None]] = []

    async def reconcile(ctx, args, invocation_id):
        seen = await ctx.read(
            "fabricated-target", lambda: target.read_text() if target.exists() else None
        )
        checks.append((invocation_id, seen))
        if seen != invocation_id:
            return Unknown()  # Not found yet: the old call can still write.
        return Completed(invocation_id=invocation_id, output="target shows the write")

    monkeypatch.setattr(run.tool, "reconcile", reconcile, raising=False)
    async with RetainedCleanup() as children:
        first = await OwnedProcess.spawn(
            sys.executable,
            "-u",
            str(Path(__file__).with_name("postgres_close_process.py")),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        children.add(first.close)
        await first.send_json(
            {
                "connection": postgres_server.get_uri(),
                "schema": d.schema,
                "owner": d.actor.id,
                "target": str(target),
                "limits": limits.model_dump(mode="json"),
                "client_limits": client_limits.model_dump(mode="json"),
            }
        )
        closed = await first.event()
        assert (closed["event"], closed["drained"]) == ("closed", False)
        sid = str(closed["session"])
        async with Tether(
            engine=run.engine, store=factory, history=h.provider, limits=client_limits
        ) as app:
            client = app.client(h.actor)
            await lose_turn(h, run, sid, "second", monkeypatch)
            assert (await (await client.resume(sid)).result()).stop_reason == "final"
            assert not run.tool.calls
            assert (await client.get(sid)).summary.unresolved_effect_count == 1
            entries = (await client.entries(sid, start=0, limit=client_limits.max_page_size)).items
            intent = next(e for e in entries if e.key and e.key.startswith("intent:"))
            original = str(intent.facts["invocation_id"])
            # This process asked about the first one's call while its target was still empty.
            assert checks == [(original, None)]
            assert await first.command("finish") == {"event": "finished", "drained": True}
            await lose_turn(h, run, sid, "third", monkeypatch)
            assert (await (await client.resume(sid)).result()).stop_reason == "final"
            assert checks[1:] == [(original, original)]
            assert len(run.tool.calls) == 1
            assert (await client.get(sid)).summary.unresolved_effect_count == 0
        assert app.drained
        assert await first.wait() == 0
