"""An explicit resume may settle an unknown effect from a tool's read-only check."""

import asyncio

import pytest
from pydantic import ValidationError
from test_gated_execution import DemoGuard, DemoTool, final, proposal
from test_resume_engine import build, interrupted
from test_resume_engine import recovery as recovery

import tether.engine.reconcile as reconcile_module
from tether.models.testing import ScriptedModel
from tether.types.execution import (
    GuardVerdict,
    Resolution,
    ResolutionConflict,
    ToolOutput,
)
from tether.types.reconciliation import Completed, NotCompleted, Unknown
from tether.types.tooling import Normalized

pytestmark = [pytest.mark.anyio, pytest.mark.parametrize("recovery", ["jsonl"], indirect=True)]


async def completed(ctx, invocation_id):
    seen = await ctx.read("fabricated-target", lambda: "target shows the write")
    return Completed(invocation_id=invocation_id, output=seen)


async def missing(ctx, invocation_id):
    return NotCompleted(invocation_id=invocation_id)


class TargetTool(DemoTool):
    def __init__(self, check=completed):
        super().__init__()
        self.check, self.contexts = check, []

    async def reconcile(self, ctx, args, invocation_id):
        self.contexts.append(ctx)
        return await self.check(ctx, invocation_id)


async def crashed(h, monkeypatch, tool, *script):
    run = build(h, tool=tool, model=ScriptedModel(list(script) or [proposal(), final()]))
    return run, await interrupted(h, run, "intent", monkeypatch)


async def resumed(h, run, sid, turn="continued", **options):
    fresh = build(h, tool=run.tool, model=run.model, spec=run.spec, **options)
    async with h.store.turn(sid, h.actor.id, turn_id=turn) as log:
        result = await fresh.engine.resume(h.actor, log)
    return fresh, result


async def journal(h, sid):
    return (await h.store.entries(sid, h.actor.id, start=0, limit=1000)).items


async def unknown_count(h, sid):
    return (await h.store.get(sid, h.actor.id)).summary.unresolved_effect_count


def resolutions(entries):
    return [e.facts for e in entries if e.kind == "resolved"]


def roles(request):
    return [m.role for m in request.messages]


async def test_completed_evidence_settles_once_with_a_guarded_notice(recovery, monkeypatch):
    h, guard, tool = recovery, DemoGuard(), TargetTool()
    run, sid = await crashed(h, monkeypatch, tool)
    fresh, result = await resumed(h, run, sid, guards=(guard,))
    (facts,) = resolutions(await journal(h, sid))
    assert (facts["outcome"], facts["evidence"], facts["reason"]) == (
        "completed",
        "reconciler",
        "reconciler",
    )
    assert result.stop_reason == "final"
    assert not tool.calls
    assert guard.seen == ["target shows the write"]
    assert run.model.requests[-1].messages[-1].content == (
        "resolution notice: target shows the write"
    )
    assert tool.contexts[0].capabilities == {}
    other = Resolution(
        invocation_id=facts["invocation_id"], outcome="not_completed", reason="operator"
    )
    with pytest.raises(ResolutionConflict):
        async with h.store.turn(sid, h.actor.id, turn_id="operator") as log:
            await fresh.engine.resolve(h.actor, log, other)


@pytest.mark.parametrize("claim", [{"evidence": "reconciler"}, {"notice": "unguarded"}])
async def test_the_public_resolution_cannot_claim_a_target_check(recovery, claim):
    with pytest.raises(ValidationError):
        Resolution(invocation_id="one", outcome="completed", reason="operator", **claim)


async def test_notice_follows_the_sibling_calls_of_a_partial_group(recovery, monkeypatch):
    h, tool, first = recovery, TargetTool(), proposal()
    group = first.model_copy(
        update={"tool_calls": first.tool_calls + proposal(call_id="second").tool_calls}
    )
    run, sid = await crashed(h, monkeypatch, tool, group, proposal(call_id="third"), final())
    _, result = await resumed(h, run, sid)
    assert result.stop_reason == "final"
    before = ["user", "assistant", "tool", "tool", "assistant"]
    assert [roles(r) for r in run.model.requests[1:]] == [before, [*before, "assistant", "tool"]]
    # The sibling stayed blocked. A call proposed after the decision runs.
    assert len(tool.calls) == 1
    assert await unknown_count(h, sid) == 0


async def test_not_completed_evidence_does_not_send_the_effect(recovery, monkeypatch):
    h, tool = recovery, TargetTool(missing)
    run, sid = await crashed(h, monkeypatch, tool)
    _, result = await resumed(h, run, sid)
    (facts,) = resolutions(await journal(h, sid))
    assert facts["outcome"] == "not_completed"
    assert result.stop_reason == "final"
    assert not tool.calls
    assert roles(run.model.requests[-1]) == ["user", "assistant", "tool"]


async def test_a_later_explicit_resume_checks_an_effect_left_unknown(recovery, monkeypatch):
    h, answers = recovery, [Unknown(), None]

    async def later(ctx, invocation_id):
        return answers.pop(0) or NotCompleted(invocation_id=invocation_id)

    tool = TargetTool(later)
    run, sid = await crashed(h, monkeypatch, tool)
    original = h.store.append

    async def lose_end(session_id, owner, generation, entries):
        if any(e.kind == "turn_ended" for e in entries):
            raise RuntimeError("fabricated_second_loss")
        return await original(session_id, owner, generation, entries)

    monkeypatch.setattr(h.store, "append", lose_end)
    with pytest.raises(RuntimeError, match="second_loss"):
        await resumed(h, run, sid)
    monkeypatch.setattr(h.store, "append", original)
    assert await unknown_count(h, sid) == 1
    await resumed(h, run, sid, turn="later")
    assert await unknown_count(h, sid) == 0
    assert not tool.calls


class Cancelling(DemoGuard):
    async def check(self, value, session):
        raise asyncio.CancelledError


class Refusing(DemoGuard):
    def __init__(self, verdict):
        super().__init__()
        self.verdict = verdict

    async def check(self, value, session):
        return self.verdict


def answering(value):
    async def check(ctx, invocation_id):
        if isinstance(value, BaseException):
            raise value
        return value(invocation_id)

    return check


def sized(text):
    return answering(lambda inv: Completed(invocation_id=inv, output=text))


INCONCLUSIVE = {
    "raises": (answering(RuntimeError("fabricated")), None),
    "not_evidence": (answering(lambda inv: {"invocation_id": inv}), None),
    "other_call": (answering(lambda inv: NotCompleted(invocation_id="other")), None),
    "unknown": (answering(lambda inv: Unknown(invocation_id=inv)), None),
    "invalid_value": (answering(lambda inv: Completed.model_construct(invocation_id=inv)), None),
    "oversized": (sized("x" * 2_000_000), None),
    "bad_output": (
        answering(
            lambda inv: Completed(invocation_id=inv, output="x").model_copy(update={"output": 1})
        ),
        None,
    ),
    "settlement": (
        answering(
            lambda inv: Completed(invocation_id=inv, output="x").model_copy(
                update={"output": ToolOutput(text="x").model_copy(update={"settlement": "stage"})}
            )
        ),
        None,
    ),
    "withheld": (completed, Refusing(type("V", (), {"outcome": "withheld"})())),
    "bad_guard_reply": (completed, Refusing(None)),
    "duck_verdict": (completed, Refusing(type("V", (), {"outcome": "ok"})())),
    "check_cancels_itself": (answering(asyncio.CancelledError()), None),
    "guard_cancels_itself": (completed, Cancelling()),
}


@pytest.mark.parametrize("case", INCONCLUSIVE)
async def test_inconclusive_evidence_leaves_the_barrier(recovery, monkeypatch, case):
    h = recovery
    check, guard = INCONCLUSIVE[case]
    tool = TargetTool(check)
    run, sid = await crashed(h, monkeypatch, tool, proposal(), proposal(call_id="next"), final())
    _, result = await resumed(h, run, sid, guards=(guard,) if guard else ())
    entries = await journal(h, sid)
    assert result.stop_reason == "final"
    assert tool.contexts
    assert not tool.calls
    assert not resolutions(entries)
    assert await unknown_count(h, sid) == 1
    assert any(e.facts.get("reason") == "effect_unresolved" for e in entries)


async def test_a_timed_out_check_loses_its_read_access(recovery, monkeypatch):
    h, fetched = recovery, []

    async def late(ctx, invocation_id):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await ctx.read("fabricated-target", lambda: fetched.append(True))
        return NotCompleted(invocation_id=invocation_id)

    tool = TargetTool(late)
    run, sid = await crashed(h, monkeypatch, tool)
    tool.timeout_seconds = 0.05
    _, result = await resumed(h, run, sid)
    assert result.stop_reason == "final"
    assert tool.contexts
    assert not fetched
    assert not resolutions(await journal(h, sid))


async def test_an_unlanded_notice_does_not_block_later_evidence(recovery, monkeypatch):
    h, answers = recovery, ["first reading", "second reading"]

    async def changing(ctx, invocation_id):
        return Completed(invocation_id=invocation_id, output=answers.pop(0))

    run, sid = await crashed(h, monkeypatch, TargetTool(changing))
    original = h.store.append

    async def refuse(session_id, owner, generation, entries):
        if any(e.kind == "resolved" for e in entries):
            raise RuntimeError("fabricated_rejected_append")
        return await original(session_id, owner, generation, entries)

    monkeypatch.setattr(h.store, "append", refuse)
    with pytest.raises(RuntimeError, match="rejected_append"):
        await resumed(h, run, sid)
    monkeypatch.setattr(h.store, "append", original)
    await resumed(h, run, sid, turn="later")
    assert await unknown_count(h, sid) == 0
    assert run.model.requests[-1].messages[-1].content == "resolution notice: second reading"


@pytest.mark.parametrize("stubborn", [False, True])
async def test_a_guard_reply_after_the_deadline_settles_nothing(recovery, monkeypatch, stubborn):
    h, release = recovery, asyncio.Event()

    class Late(DemoGuard):
        async def check(self, value, session):
            try:
                await release.wait()
            except asyncio.CancelledError:
                if stubborn:
                    await release.wait()
            return GuardVerdict(outcome="ok")

    run, sid = await crashed(h, monkeypatch, TargetTool())
    fresh = build(h, tool=run.tool, model=run.model, spec=run.spec, guards=(Late(),))
    fresh.engine.limits = fresh.engine.limits.model_copy(update={"hook_timeout_seconds": 1.0})
    try:
        async with asyncio.timeout(30):
            async with h.store.turn(sid, h.actor.id, turn_id="continued") as log:
                result = await fresh.engine.resume(h.actor, log)
        assert result.stop_reason == "final"
        assert not resolutions(await journal(h, sid))
    finally:
        release.set()


async def test_cancelling_the_resume_still_cancels_a_waiting_check(recovery, monkeypatch):
    h, asked = recovery, asyncio.Event()

    async def waiting(ctx, invocation_id):
        asked.set()
        await asyncio.Event().wait()

    run, sid = await crashed(h, monkeypatch, TargetTool(waiting))
    resume = asyncio.create_task(resumed(h, run, sid))
    await asked.wait()
    resume.cancel()
    with pytest.raises(asyncio.CancelledError):
        await resume


@pytest.mark.parametrize(("changed", "asked"), [((), 4), ((2, 3, 4, 5), 1)])
async def test_the_limit_counts_only_effects_whose_check_is_asked(
    recovery, monkeypatch, changed, asked
):
    h, tool = recovery, TargetTool(missing)
    proposals = tuple(proposal(count=str(n), call_id=f"call{n}").tool_calls[0] for n in range(1, 6))
    group = proposal().model_copy(update={"tool_calls": proposals})

    async def lost(ctx, args):
        raise RuntimeError("fabricated_lost_reply")

    tool.run = lost
    run = build(h, tool=tool, model=ScriptedModel([group, final()]))
    with monkeypatch.context() as scope:
        # The barrier allows one unknown effect at a time, so lift it to leave five.
        scope.setattr("tether.engine.tools.ToolExecutor.unresolved", lambda self, inv: False)
        sid = await interrupted(h, run, "final", scope)
    assert await unknown_count(h, sid) == 5
    normalize = reconcile_module.normalize

    def mismatching(selected, arguments, limit):
        value = normalize(selected, arguments, limit)
        if int(arguments["count"]) in changed:
            return Normalized(value.value, value.arguments, "0" * 64)
        return value

    monkeypatch.setattr(reconcile_module, "normalize", mismatching)
    await resumed(h, run, sid)
    assert len(tool.contexts) == asked
    assert await unknown_count(h, sid) == 5 - asked
