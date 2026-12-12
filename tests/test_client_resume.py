"""Task-owned public resume uses durable local acceptance and current source results."""

import asyncio
import logging
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from test_client_turns import WaitingModel, entered
from test_gated_execution import DemoTool, MutablePolicy, final, proposal
from test_resume_engine import build, interrupted
from test_resume_engine import recovery as recovery

from tether import Tether
from tether.engine.governance import utc_now
from tether.models.testing import ScriptedModel
from tether.sessions.recovering import Recovering
from tether.types.execution import Actor, Answer, ExecutionDenied, NotInterrupted
from tether.types.reconciliation import NotCompleted
from tether.types.storage import RecoveredTurn, TurnInProgress, Unsupported

pytestmark = pytest.mark.anyio


def app_for(h, engine, client_limits):
    return Tether(
        engine=engine,
        store=h.store,
        history=h.provider,
        limits=client_limits,
        resume="off" if h.store.capabilities.durability == "none" else "report",
    )


async def test_resume_requires_durable_fenced_store_and_materializes_chain(
    recovery, monkeypatch, client_limits
):
    h = recovery
    run = build(h)
    sid = await interrupted(h, run, "proposal", monkeypatch)
    fresh = build(h, tool=run.tool, model=run.model, spec=run.spec)
    async with app_for(h, fresh.engine, client_limits) as app:
        client = app.client(h.actor)
        if h.store.capabilities.durability == "none":
            with pytest.raises(Unsupported):
                await client.resume(sid)
            assert not run.tool.calls
            assert (await client.get(sid)).summary.turn_count == 1
        else:
            handle = await client.resume(sid)
            result = await handle.result()
            assert result.stop_reason == "final"
            assert result.messages[0].role == "user"
            assert result.messages[-1].role == "assistant"
            assert len(run.tool.calls) == 1
            assert (await client.get(sid)).summary.turn_count == 2
            with pytest.raises(NotInterrupted):
                await client.resume(sid)
    assert app.drained


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
async def test_resume_acceptance_precedes_blocked_model_and_waiter_cancel_isolated(
    recovery, monkeypatch, client_limits
):
    h = recovery
    run = build(h)
    sid = await interrupted(h, run, "input", monkeypatch)
    model = WaitingModel()
    fresh = build(h, tool=run.tool, model=model, spec=run.spec)
    async with app_for(h, fresh.engine, client_limits) as app:
        client = app.client(h.actor)
        handle = await client.resume(sid)
        await entered(model, app.turns.jobs[sid].task)
        summary = (await client.get(sid)).summary
        assert summary.status == "running"
        assert summary.active_turn_id == handle.turn_id
        assert not summary.resumable
        assert summary.turn_count == 2
        waiter = asyncio.create_task(handle.result())
        await asyncio.sleep(0)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        with pytest.raises(TurnInProgress):
            await client.resume(sid)
        model.release.set()
        assert (await handle.result()).stop_reason == "final"
    assert app.drained


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
async def test_pending_rebind_is_visible_and_confirmable_through_public_client(
    recovery, monkeypatch, client_limits
):
    h = recovery
    run = build(h)
    sid = await interrupted(h, run, "pending", monkeypatch)
    fresh = build(h, tool=run.tool, model=run.model, spec=run.spec)
    async with app_for(h, fresh.engine, client_limits) as app:
        client = app.client(h.actor)
        old = await client.pending(sid)
        assert old is not None
        handle = await client.resume(sid)
        waiting = await handle.result()
        assert waiting.stop_reason == "confirmation_required"
        assert waiting.pending[0].invocation_id == old.invocation_id
        assert not run.tool.calls
        continued = await client.confirm(sid, old.invocation_id, Answer(approved=True))
        assert continued is not None
        assert continued.turn_id == handle.turn_id
        assert (await continued.result()).stop_reason == "final"
        assert len(run.tool.calls) == 1
        assert (await client.get(sid)).summary.turn_count == 2
    assert app.drained


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
async def test_resume_policy_denial_does_not_accept_a_new_turn(
    recovery, monkeypatch, client_limits
):
    h = recovery
    run = build(h)
    sid = await interrupted(h, run, "proposal", monkeypatch)
    fresh = build(h, tool=run.tool, model=run.model, spec=run.spec)
    policy = MutablePolicy()
    policy.deny.add("resume")
    fresh.engine.policy = policy
    async with app_for(h, fresh.engine, client_limits) as app:
        client = app.client(h.actor)
        with pytest.raises(ExecutionDenied):
            await client.resume(sid)
        summary = (await client.get(sid)).summary
        assert summary.resumable
        assert summary.turn_count == 1
        assert not run.tool.calls
        assert len(run.model.requests) == 1
    assert app.drained


class FreshCredential:
    async def authorization(self) -> str:
        return "fabricated" + "_credential"


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
async def test_resume_uses_present_actor_principal_and_credential(
    recovery, monkeypatch, client_limits
):
    h = recovery
    run = build(h)
    sid = await interrupted(h, run, "input", monkeypatch)
    fresh = build(h, tool=run.tool, model=run.model, spec=run.spec)
    credential = FreshCredential()
    actor = Actor(id=h.actor.id, principal="current-principal", credential=credential)
    original, observed = run.model.stream, []

    async def capture(request):
        observed.append((request.tags.principal, request.credential is credential))
        async for item in original(request):
            yield item

    monkeypatch.setattr(run.model, "stream", capture)
    async with app_for(h, fresh.engine, client_limits) as app:
        handle = await app.client(actor).resume(sid)
        assert (await handle.result()).stop_reason == "final"
        assert all(r.tags.principal == actor.principal for r in run.model.requests)
        assert observed == [(actor.principal, True)] * len(run.model.requests)
        assert all(r.credential is None for r in run.model.requests)
    assert app.drained


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
async def test_resume_after_actual_root_and_engine_reopen_keeps_original_invocation(
    recovery,
    monkeypatch,
    client_limits,
    tmp_path,
):
    from tether.history.jsonl import JsonlHistory
    from tether.stores.jsonl import JsonlRoot, JsonlSessionStore

    h = recovery
    run = build(h, safe=True)
    sid = await interrupted(h, run, "result", monkeypatch)
    invocation = run.tool.calls[0][0]
    assert await run.engine.aclose()
    assert await h.store.aclose()
    root = await JsonlRoot.open(tmp_path)
    h.store = await JsonlSessionStore.open(root)
    h.provider = await JsonlHistory.open(root)
    fresh = build(h, safe=True, tool=run.tool, model=run.model, spec=run.spec)
    async with app_for(h, fresh.engine, client_limits) as app:
        client = app.client(h.actor)
        handle = await client.resume(sid)
        result = await handle.result()
        assert result.stop_reason == "final"
        assert {inv for inv, _ in run.tool.calls} == {invocation}
        assert len(run.tool.calls) == 2
        assert (await client.get(sid)).summary.unresolved_effect_count == 0
    assert app.drained


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
async def test_resume_cannot_use_denied_originals_as_empty_history(
    recovery, monkeypatch, client_limits
):
    from tether.types.history import HistoryValue

    h = recovery
    run = build(h)
    sid = await interrupted(h, run, "proposal", monkeypatch)
    fresh = build(h, tool=run.tool, model=run.model, spec=run.spec)

    async def denied(refs, *, actor):
        return tuple(HistoryValue(ref=ref, status="denied") for ref in refs)

    monkeypatch.setattr(h.provider, "read", denied)
    async with app_for(h, fresh.engine, client_limits) as app:
        client = app.client(h.actor)
        with pytest.raises(ExecutionDenied):
            await client.resume(sid)
        summary = (await client.get(sid)).summary
        assert summary.turn_count == 1
        assert summary.resumable
        assert not run.tool.calls
        assert len(run.model.requests) == 1
    assert app.drained


def expire(store, session_id, *, seconds=-1):
    """Move a dead process's lease deadline without waiting for its window."""
    lease = store.leases.active[session_id]
    until = utc_now() + timedelta(seconds=seconds)
    store.leases.active[session_id] = replace(lease, expires_at=until)


async def resumed(app):
    """Wait for every queued identity request and the turns it started."""
    async with asyncio.timeout(300):
        await app._recovering.queue.join()
        await app.turns.wait_closed()


def automatic(h, engine, client_limits, resume_actor, interval: float | None = 60.0):
    return Tether(
        engine=engine,
        store=h.store,
        history=h.provider,
        limits=client_limits,
        resume="auto",
        resume_actor=resume_actor,
        recover_interval=interval,
    )


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
async def test_auto_resume_without_recover_interval_is_a_configuration_error(
    recovery, client_limits
):
    h = recovery
    with pytest.raises(Unsupported, match="auto_resume_requires_recover_interval"):
        automatic(h, build(h).engine, client_limits, None, interval=None)


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
async def test_auto_resume_takes_expiring_leases_through_the_resume_planner(
    recovery, monkeypatch, client_limits
):
    h = recovery
    model = ScriptedModel([proposal(), proposal(), final(), final()])
    run = build(h, safe=True, model=model)
    sids = [await interrupted(h, run, "result", monkeypatch, died=True) for _ in range(2)]
    for sid in sids:
        # Still live at open, however long a loaded machine took to get here.
        expire(h.store, sid, seconds=3600)
    invocations = [invocation for invocation, _ in run.tool.calls]
    fresh = build(h, safe=True, tool=run.tool, model=model, spec=run.spec)

    asked, both = [], asyncio.Event()

    async def identify(session_id):
        asked.append(session_id)
        if len(asked) == len(sids):
            both.set()
        return h.actor

    limits = client_limits.model_copy(update={"max_active_turns": 1})
    async with automatic(h, fresh.engine, limits, identify, interval=0.01) as app:
        client = app.client(h.actor)
        # A quick restart: both leases are still live, so startup recovery finds nothing.
        assert not app.recovered
        assert (await client.get(sids[0])).summary.status == "running"
        for sid in sids:
            expire(h.store, sid)
        async with asyncio.timeout(300):
            await both.wait()
        await resumed(app)
        assert sorted(asked) == sorted(sids)
        for sid in sids:
            summary = (await client.get(sid)).summary
            assert (summary.status, summary.turn_count) == ("idle", 2)
            assert summary.unresolved_effect_count == 0
            entries = (await client.entries(sid, start=0, limit=limits.max_page_size)).items
            assert [e.facts["resumes"] for e in entries if e.kind == "turn_resumed"] == ["original"]
        rerun = [invocation for invocation, _ in run.tool.calls][2:]
        assert sorted(rerun) == sorted(invocations)
    assert app.drained


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
@pytest.mark.parametrize("identity", ["absent", "declines", "raises", "policy_denies"])
async def test_auto_resume_without_a_usable_identity_stays_interrupted(
    recovery, monkeypatch, client_limits, caplog, identity
):
    h = recovery
    run = build(h, safe=True)
    sid = await interrupted(h, run, "result", monkeypatch, died=True)
    expire(h.store, sid)
    before = len(run.tool.calls), len(run.model.requests)
    fresh = build(h, safe=True, tool=run.tool, model=run.model, spec=run.spec)
    if identity == "policy_denies":
        policy = MutablePolicy()
        policy.deny.add("resume")
        fresh.engine.policy = policy
    asked = []

    async def identify(session_id):
        asked.append(session_id)
        if identity == "raises":
            raise RuntimeError("fabricated identity failure")
        return h.actor if identity == "policy_denies" else None

    supplied = None if identity == "absent" else identify
    with caplog.at_level(logging.WARNING, logger="tether"):
        async with automatic(h, fresh.engine, client_limits, supplied) as app:
            await app._recovering.queue.join()
            client = app.client(h.actor)
            summary = (await client.get(sid)).summary
            assert (summary.status, summary.turn_count) == ("interrupted", 1)
            entries = (await client.entries(sid, start=0, limit=client_limits.max_page_size)).items
        assert app.drained
    assert (len(run.tool.calls), len(run.model.requests)) == before
    assert asked == ([] if identity == "absent" else [sid])
    refusal = {"raises": "RuntimeError", "policy_denies": "ExecutionDenied"}.get(identity)
    expected = [f"auto_resume_refused session={sid} error={refusal}"] if refusal else []
    if identity == "declines":
        expected = [f"auto_resume_declined session={sid} reason=no_actor"]
    assert caplog.messages == expected
    denied = [
        e
        for e in entries
        if e.kind == "authorization"
        and (e.facts["action"], e.facts["allowed"]) == ("resume", False)
    ]
    assert len(denied) == (identity == "policy_denies")


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
async def test_auto_resume_keeps_the_unknown_effect_barrier(recovery, monkeypatch, client_limits):
    h = recovery
    model = ScriptedModel([proposal(), proposal(call_id="again"), final()])
    checked = []

    async def reconcile(ctx, args, invocation_id):
        checked.append(invocation_id)
        return NotCompleted(invocation_id=invocation_id)

    tool = DemoTool()
    monkeypatch.setattr(tool, "reconcile", reconcile, raising=False)
    run = build(h, tool=tool, model=model)
    sid = await interrupted(h, run, "result", monkeypatch, died=True)
    expire(h.store, sid)
    assert len(run.tool.calls) == 1
    fresh = build(h, tool=run.tool, model=model, spec=run.spec)

    async def identify(session_id):
        return h.actor

    async with automatic(h, fresh.engine, client_limits, identify) as app:
        client = app.client(h.actor)
        await resumed(app)
        summary = (await client.get(sid)).summary
        assert (summary.status, summary.turn_count) == ("idle", 2)
        assert summary.unresolved_effect_count == 1
        entries = (await client.entries(sid, start=0, limit=client_limits.max_page_size)).items
        reasons = [e.facts.get("reason") for e in entries if e.kind == "tool_call"]
        assert "outcome_unknown" in reasons
        assert "effect_unresolved" in reasons
        assert len(run.tool.calls) == 1
        # An automatic resume never asks the tool about its target.
        assert not checked
    assert app.drained


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
async def test_close_cancels_interval_recovery_and_a_waiting_automatic_resume(
    recovery, monkeypatch, client_limits
):
    h = recovery
    run = build(h)
    sid = await interrupted(h, run, "input", monkeypatch, died=True)
    expire(h.store, sid)
    fresh = build(h, tool=run.tool, model=run.model, spec=run.spec)
    waiting, cancelled = asyncio.Event(), []

    async def identify(session_id):
        waiting.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.append(session_id)
            raise

    async with automatic(h, fresh.engine, client_limits, identify, interval=0.01) as app:
        async with asyncio.timeout(300):
            await waiting.wait()
        loop = app._recovering._loop
    assert app.drained
    assert cancelled == [sid]
    assert loop is not None
    assert loop.done()
    assert not run.model.requests


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
async def test_queued_resume_refuses_an_interruption_recovery_did_not_close(
    recovery, monkeypatch, client_limits, caplog
):
    h = recovery
    run = build(h)
    sid = await interrupted(h, run, "input", monkeypatch, died=True)
    expire(h.store, sid)
    fresh = build(h, tool=run.tool, model=run.model, spec=run.spec)

    def fail(*args):
        raise RuntimeError("fabricated_setup_failure")

    async def identify(session_id):
        # Someone resumes explicitly, and that continuation is interrupted in turn.
        monkeypatch.setattr(run.engine, "_create", fail)
        with pytest.raises(RuntimeError, match="fabricated_setup_failure"):
            async with h.store.turn(sid, h.actor.id, turn_id="other") as log:
                await run.engine.resume(h.actor, log)
        return h.actor

    with caplog.at_level(logging.WARNING, logger="tether"):
        async with automatic(h, fresh.engine, client_limits, identify) as app:
            await resumed(app)
            page = await app.client(h.actor).entries(sid, start=0, limit=100)
    assert [e.facts["resumes"] for e in page.items if e.kind == "turn_resumed"] == ["original"]
    assert not run.tool.calls
    assert not run.model.requests
    assert caplog.messages == [f"auto_resume_refused session={sid} error=NotInterrupted"]


def stubborn(behavior, seen):
    """An identity callback that mishandles the cancellation of its first request."""
    never = asyncio.Event()

    async def identify(session_id):
        if session_id == "second":
            return Actor(id="owner")
        seen.set()
        if behavior == "cancels_itself":
            task = asyncio.current_task()
            assert task is not None
            task.cancel()
        try:
            await never.wait()
        except asyncio.CancelledError:
            if behavior == "returns_late":
                return Actor(id="owner")
            if behavior == "returns_on_close":
                return None
            if behavior == "waits_again":
                await never.wait()
            raise

    return identify


@pytest.mark.parametrize(
    "behavior", ["returns_late", "returns_on_close", "cancels_itself", "waits_again"]
)
async def test_identity_callback_cannot_dispatch_late_or_strand_recovery(behavior):
    dispatched, seen, second = [], asyncio.Event(), asyncio.Event()

    async def resume(actor, session_id, **kwargs):
        dispatched.append(session_id)
        second.set()

    turns = tuple(
        RecoveredTurn(session_id=sid, turn_id="original", resumable=True)
        for sid in ("first", "second")
    )

    async def recover(*, now):
        return turns

    owner: Any = SimpleNamespace(
        jobs={},
        access=SimpleNamespace(limits=SimpleNamespace(max_active_turns=2)),
        resume=resume,
    )
    store: Any = SimpleNamespace(recover=recover)
    recovering = Recovering(
        store=store,
        turns=owner,
        clock=utc_now,
        interval=60,
        resume_actor=stubborn(behavior, seen),
        actor_timeout=60 if behavior == "returns_on_close" else 0.01,
    )
    await recovering.open()
    async with asyncio.timeout(5):
        await seen.wait()
        if behavior != "returns_on_close":
            await second.wait()
    recovering.stop()
    async with asyncio.timeout(5):
        await recovering.wait()
    assert dispatched == ([] if behavior == "returns_on_close" else ["second"])


@pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)
async def test_close_during_startup_recovery_waits_and_starts_no_consumer(
    recovery, monkeypatch, client_limits
):
    h = recovery
    started, release = asyncio.Event(), asyncio.Event()

    async def held(*, now):
        started.set()
        await release.wait()
        return ()

    async def identify(session_id):
        return h.actor

    monkeypatch.setattr(h.store, "recover", held)
    app = automatic(h, build(h).engine, client_limits, identify)
    opening = asyncio.create_task(app.__aenter__())
    async with asyncio.timeout(60):
        await started.wait()
    closing = asyncio.create_task(app.aclose())
    done, _ = await asyncio.wait({closing}, timeout=0.05)
    assert not done, "close must not release the store while recovery is writing"
    release.set()
    await opening
    assert await closing
    assert app._recovering._loop is None
