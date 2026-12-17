"""One read_session gate stands for one load of stored messages, with its count and range."""

import asyncio
from collections import Counter
from typing import Any

import pytest
from test_engine_telemetry import make_engine, spec
from test_gated_execution import Harness, MutablePolicy, final, proposal

from tether.engine.context.sources import capture
from tether.engine.governance import Governance
from tether.engine.observers.metadata import Scope, record
from tether.testing.execution import MemoryHistory, MemoryTurnLog
from tether.testing.telemetry import ListAuditSink
from tether.types import Message
from tether.types.context import ContextError
from tether.types.execution import (
    Actor,
    Entry,
    ExecutionDenied,
    ExecutionLimits,
    NewEntry,
    SessionState,
)
from tether.types.usage import UsageLedger

pytestmark = pytest.mark.anyio

ACTOR = Actor(id="fabricated-owner")
COVERAGE = ("message_count", "first_position", "last_position")


@pytest.fixture
def anyio_backend():
    return "asyncio"


class OrderedHistory(MemoryHistory):
    """Records each read with the gates that the journal already held at that moment."""

    def __init__(self, log):
        super().__init__()
        self.log, self.reads = log, []
        self.replaced = {}

    async def read(self, ref, *, actor, session_id):
        self.reads.append((ref.key, len(gates(self.log))))
        value = await super().read(ref, actor=actor, session_id=session_id)
        return self.replaced.get(ref.key, value)


def gates(log):
    return [e for e in log.entries if e.kind == "authorization"]


def covered(entry):
    return tuple(entry.facts.get(name) for name in COVERAGE)


async def stored(count, policy=None, **limits: Any):
    """A governed session with `count` messages, each after an unrelated journal entry."""
    log = MemoryTurnLog(SessionState(id="session", owner=ACTOR.id), turn_id="turn")
    history = OrderedHistory(log)
    for number in range(count):
        ref = await history.put(
            actor=ACTOR,
            session_id="session",
            key=str(number),
            message=Message(role="user", content=f"Fabricated content {number}"),
        )
        await log.append(
            [NewEntry(kind="note"), NewEntry(kind="message", turn_id="turn", history_ref=ref)]
        )
    gov = Governance(
        ACTOR, log, history, policy or MutablePolicy(), "turn", ExecutionLimits(**limits)
    )
    return gov, history


@pytest.mark.parametrize("count", [1, 3])
@pytest.mark.parametrize("load", ["messages", "capture"])
async def test_one_load_asks_one_committed_gate_before_any_read(count, load):
    policy = MutablePolicy()
    gov, history = await stored(count, policy)
    if load == "messages":
        contents = [m.content for m in await gov.messages()]
    else:
        snapshot = await capture(gov, 100_000, frozenset({"turn"}))
        contents = [s.message.content for s in snapshot.sources]
    assert contents == [f"Fabricated content {n}" for n in range(count)]
    assert [r.action for r in policy.seen] == ["read_session"]
    (gate,) = gates(gov.log)
    assert gate.facts["allowed"] is True
    assert covered(gate) == (count, 1, 2 * count - 1)
    assert history.reads == [(str(n), 1) for n in range(count)]
    assert "Fabricated content" not in str(gate.model_dump())


async def test_load_of_nothing_asks_nothing():
    policy = MutablePolicy()
    gov, _ = await stored(0, policy)
    assert await gov.messages() == ()
    assert policy.seen == []
    assert gates(gov.log) == []


@pytest.mark.parametrize("refusal", ["denied", "raises", "timeout"])
async def test_refused_gate_reads_no_message(refusal):
    policy = MutablePolicy()
    if refusal == "denied":
        policy.deny.add("read_session")
    elif refusal == "raises":
        policy.fail = True
    else:

        async def stall(request):
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

        policy.authorize = stall
    gov, history = await stored(3, policy, hook_timeout_seconds=0.01)
    with pytest.raises(ExecutionDenied) as refused:
        await gov.messages()
    assert refused.value.reason == ("allowed" if refusal == "denied" else "policy_unavailable")
    assert history.reads == []
    (gate,) = gates(gov.log)
    assert gate.facts["allowed"] is False
    assert covered(gate) == (3, 1, 5)


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        ("missing", "history_unavailable"),
        ("content", "history_unavailable"),
        ("digest", "source_integrity"),
        ("unreachable", "unreachable_source"),
    ],
)
async def test_one_bad_message_refuses_the_whole_load(damage, reason):
    gov, history = await stored(3)
    sources = [e for e in gov.log.entries if e.kind == "message"]
    other = Message(role="user", content="Fabricated replacement")
    if damage == "missing":
        del history._values[("session", "1")]
    elif damage == "content":
        history._values[("session", "1")] = (ACTOR.id, other)
    elif damage == "digest":
        history.replaced["1"] = other
    else:
        sources[1] = sources[1].model_copy(update={"history_ref": sources[0].history_ref})
    with pytest.raises(ExecutionDenied) as refused:
        await gov.read_back(sources)
    assert refused.value.reason == reason
    assert len(gates(gov.log)) == 1
    assert "2" not in [key for key, _ in history.reads]


async def test_context_load_stops_at_its_source_bound():
    gov, history = await stored(3)
    with pytest.raises(ContextError, match="context_exhausted"):
        await capture(gov, 500, frozenset({"turn"}))
    assert "2" not in [key for key, _ in history.reads]


async def test_each_load_asks_again_and_follows_a_changed_answer():
    policy = MutablePolicy()
    gov, history = await stored(2, policy)
    await gov.messages()
    policy.deny.add("read_session")
    with pytest.raises(ExecutionDenied):
        await gov.messages()
    assert [g.facts["allowed"] for g in gates(gov.log)] == [True, False]
    assert len(history.reads) == 2


async def test_single_read_is_recorded_without_a_range():
    gov, _ = await stored(2)
    source = next(e for e in gov.log.entries if e.kind == "message")
    assert (await gov.read(source.history_ref, source_index=source.index)).content
    (gate,) = gates(gov.log)
    assert not set(COVERAGE) & gate.facts.keys()


async def test_gates_of_a_turn_do_not_grow_with_the_conversation(limits):
    h = Harness(limits, script=[proposal(), final()] * 3)
    turns = []
    for _ in range(3):
        seen = len(h.log.entries)
        assert (await h.run()).stop_reason == "final"
        turns.append([e for e in h.log.entries if e.index >= seen and e.kind == "authorization"])
    asked = [Counter(e.facts["action"] for e in turn) for turn in turns]
    assert asked[0] == asked[1] == asked[2]
    loads = [[covered(e) for e in turn if "message_count" in e.facts] for turn in turns]
    assert [len(turn) for turn in loads] == [len(loads[0])] * 3
    # Each of the two model steps loads the session three times, and each load has its own gate.
    counts = Counter(count for count, _, _ in loads[0])
    assert counts[1] >= 3
    assert counts[3] >= 3
    assert max(count for count, _, _ in loads[2]) > max(count for count, _, _ in loads[0])


async def test_audit_record_carries_count_and_range(limits):
    sink = ListAuditSink(capacity=128)
    engine = make_engine(limits, audit=sink)
    log = MemoryTurnLog(SessionState(id="session", owner=ACTOR.id), turn_id="phase")
    try:
        await engine.run_turn(ACTOR, log, "input marker", spec=spec())
    finally:
        assert await engine.aclose()
    rows = {r.detail["entry_position"]: r for r in sink.records if r.kind == "authorization"}
    journal = gates(log)
    assert set(rows) == {e.index for e in journal}
    for entry in journal:
        detail = rows[entry.index].detail
        assert {k: detail.get(k) for k in COVERAGE} == {k: entry.facts.get(k) for k in COVERAGE}
    assert any(r.detail.get("message_count") == 1 for r in rows.values())


@pytest.mark.parametrize("value", [True, -1, "3", 1.0, {"content": "marker"}])
async def test_audit_record_omits_a_malformed_range(value):
    facts = {"action": "read_session", "allowed": True, "reason": "allowed"}
    entry = Entry.model_validate(
        {
            "kind": "authorization",
            "index": 4,
            "at": "2026-12-17T00:00:00Z",
            "facts": facts | dict.fromkeys(COVERAGE, value),
        }
    )
    scope = Scope("owner", "session", "owner", "turn")
    row = record(entry, scope, UsageLedger(), None)
    assert row is not None
    assert not set(COVERAGE) & row.detail.keys()
