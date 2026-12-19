"""A sink may decline records before they take an audit delivery slot."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing
from contextvars import ContextVar
from types import CoroutineType
from typing import Any, cast

import pytest

from tether import Tether
from tether.context.testing import fabricated_context
from tether.engine import Engine
from tether.engine.observers.delivery import AuditDelivery
from tether.history.jsonl import JsonlHistory
from tether.history.messages import MessageHistoryAdapter
from tether.models.testing import ScriptedModel
from tether.ports import SelectiveAuditSink
from tether.stores.jsonl import JsonlSessionStore
from tether.stores.memory import MemoryFiles
from tether.testing.telemetry import ListAuditSink, SelectingAuditSink
from tether.types import JsonValue
from tether.types.client import Change, EntriesAppended
from tether.types.execution import Actor, Decision
from tether.types.storage import SessionInit, SessionPatch
from tether.types.telemetry import AuditContext, AuditRecord, TelemetryLimits

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def packet(index: int, *, declined: bool = False) -> AuditRecord:
    return AuditRecord(
        context=AuditContext(actor="owner", session_id="session", event_id=str(index)),
        kind="authorization",
        detail={"origin": "client", "allowed": True, "declined": declined},
    )


class Selective(ListAuditSink):
    """Declines what its `answer` says; records each question it was asked."""

    def __init__(self, answer, *, capacity: int = 512) -> None:
        super().__init__(capacity=capacity)
        self.answer = answer
        self.asked: list[tuple[str, dict[str, JsonValue]]] = []

    def accepts_audit(self, *, context, kind, detail):
        self.asked.append((kind, dict(detail)))
        return self.answer(context, kind, detail)


def followed(kind: str, detail) -> bool:
    """An allowed client gate: in these tests, the follower's own reads."""
    return (
        kind == "authorization"
        and detail.get("origin") == "client"
        and detail.get("action") == "read_session"
        and detail.get("allowed") is True
    )


async def drain(delivery: AuditDelivery) -> bool:
    return await delivery.aclose()


async def test_declined_records_are_never_queued_or_emitted():
    sink = Selective(lambda context, kind, detail: not detail["declined"])
    assert isinstance(sink, SelectiveAuditSink)
    delivery = AuditDelivery(sink, TelemetryLimits())
    delivery.bind()
    assert not delivery.submit(packet(0, declined=True))
    assert delivery.submit(packet(1))
    assert await drain(delivery)
    stats = delivery.stats
    assert (stats.declined, stats.enqueued, stats.delivered) == (1, 1, 1)
    assert (stats.dropped_full, stats.undelivered, stats.selection_failed) == (0, 0, 0)
    assert [record.context.event_id for record in sink.records] == ["1"]


async def test_declined_records_take_no_pending_slot():
    sink = Selective(lambda context, kind, detail: not detail["declined"])
    delivery = AuditDelivery(sink, TelemetryLimits(max_pending_events=2))
    delivery.bind()
    for index in range(50):
        assert not delivery.submit(packet(index, declined=True))
    assert delivery.submit(packet(100))
    assert delivery.submit(packet(101))
    assert delivery.stats.pending == 2
    assert await drain(delivery)
    stats = delivery.stats
    assert (stats.declined, stats.dropped_full, stats.delivered) == (50, 0, 2)


async def test_sink_without_selection_still_receives_every_record():
    sink = ListAuditSink(capacity=8)
    assert not isinstance(sink, SelectiveAuditSink)
    delivery = AuditDelivery(sink, TelemetryLimits())
    delivery.bind()
    assert delivery.submit(packet(0, declined=True))
    assert delivery.submit(packet(1))
    assert await drain(delivery)
    assert len(sink.records) == 2
    assert delivery.stats.declined == 0


@pytest.mark.parametrize(
    "answer",
    [
        lambda context, kind, detail: 1 / 0,
        lambda context, kind, detail: None,
        lambda context, kind, detail: 0,
        lambda context, kind, detail: "no",
    ],
    ids=["raises", "none", "int", "text"],
)
async def test_failing_selection_fails_open_and_is_counted(answer):
    sink = Selective(answer)
    delivery = AuditDelivery(sink, TelemetryLimits())
    delivery.bind()
    assert delivery.submit(packet(0, declined=True))
    assert await drain(delivery)
    stats = delivery.stats
    assert (stats.selection_failed, stats.declined, stats.delivered) == (1, 0, 1)
    assert len(sink.records) == 1


async def test_noncallable_selection_attribute_is_ignored():
    sink = ListAuditSink(capacity=8)
    sink.accepts_audit = False  # type: ignore[attr-defined]
    delivery = AuditDelivery(sink, TelemetryLimits())
    delivery.bind()
    assert delivery.submit(packet(0, declined=True))
    assert await drain(delivery)
    assert (delivery.stats.selection_failed, len(sink.records)) == (0, 1)


async def test_selection_cannot_change_the_delivered_record():
    def mutate(context, kind, detail):
        detail["allowed"] = False
        detail["injected"] = "marker"
        return True

    sink = Selective(mutate)
    delivery = AuditDelivery(sink, TelemetryLimits())
    delivery.bind()
    assert delivery.submit(packet(0))
    assert await drain(delivery)
    (record,) = sink.records
    assert record.detail == {"origin": "client", "allowed": True, "declined": False}


async def test_disabled_delivery_never_asks_selection():
    delivery = AuditDelivery(None, TelemetryLimits())
    delivery.bind()
    assert not delivery.submit(packet(0))
    assert delivery.stats.declined == 0
    assert await drain(delivery)


class Policy:
    async def authorize(self, request):
        return Decision(allowed=True, reason="allowed")


class Slow(ListAuditSink):
    """Each write yields to the loop, as a sink that writes to a store does."""

    async def emit(self, *, context, kind, detail):
        await asyncio.sleep(0)
        if followed(kind, detail):
            return  # discarded only here, after it took a pending slot
        await super().emit(context=context, kind=kind, detail=detail)


class SlowSelective(Slow):
    def accepts_audit(self, *, context, kind, detail):
        return not followed(kind, detail)


STARTED = 40


async def replay(tmp_path, limits, client_limits, sink: ListAuditSink):
    files = MemoryFiles()
    store, history = await JsonlSessionStore.open(files), await JsonlHistory.open(files)
    engine = Engine(
        **fabricated_context(),
        model=ScriptedModel([]),
        history=MessageHistoryAdapter(history),
        history_provider=history,
        model_limits=limits,
        policy=Policy(),
        audit=sink,
    )
    actor = Actor(id="owner")
    app = Tether(engine=engine, store=store, history=history, limits=client_limits, resume="off")
    await app.__aenter__()
    try:
        session = await store.create(actor.id, SessionInit(ref="fabricated"))
        for index in range(200):
            await store.update(session.id, actor.id, SessionPatch(title=f"Fabricated {index}"))
        last = await store.watermark(actor.id)
        client = app.client(actor)

        async def follow() -> int:
            count = 0
            changes = cast(
                AsyncGenerator[Change, None], client.follow(session_id=session.id, since=0)
            )
            async with aclosing(changes) as stream:
                async for change in stream:
                    count += 1
                    if isinstance(change, EntriesAppended) and change.seq == last:
                        return count
            raise AssertionError("follow ended before the last change")

        async def create() -> int:
            # Records the sink keeps, submitted while the followers replay: each new session
            # is one `session_started` record that must not lose its slot to follower gates.
            for index in range(STARTED):
                await client.create(ref=f"fabricated-started-{index}")
                await asyncio.sleep(0)
            return STARTED

        *counts, _ = await asyncio.gather(follow(), follow(), follow(), create())
    finally:
        closed = await app.aclose()
    return counts, closed, engine.audit_stats


def started(sink: ListAuditSink) -> int:
    return sum(1 for record in sink.records if record.kind == "session_started")


async def test_three_followers_replaying_do_not_fill_the_audit_queue(
    tmp_path, limits, client_limits
):
    sink = SlowSelective(capacity=4096)
    counts, closed, stats = await replay(tmp_path, limits, client_limits, sink)
    assert all(count >= 400 for count in counts)
    assert stats.dropped_full == 0
    assert stats.declined >= sum(counts)
    # The queue was in use: every record the sink keeps was queued and delivered.
    assert stats.enqueued == stats.delivered >= STARTED
    assert started(sink) == STARTED
    assert stats.undelivered == 0
    assert closed
    assert not any(followed(record.kind, record.detail) for record in sink.records)


async def test_the_same_replay_fills_the_queue_when_the_sink_cannot_decline(
    tmp_path, limits, client_limits
):
    # The control for the test above: the same sink, discarding only in emit.
    counts, _, stats = await replay(tmp_path, limits, client_limits, Slow(capacity=4096))
    assert all(count >= 400 for count in counts)
    assert stats.declined == 0
    assert stats.dropped_full > 0


MARKER: ContextVar[str] = ContextVar("fabricated_turn_marker", default="unset")


async def test_selection_runs_in_a_clean_context():
    seen: list[str] = []

    def peek(context, kind, detail):
        seen.append(MARKER.get())
        MARKER.set("changed by the sink")
        return True

    delivery = AuditDelivery(Selective(peek), TelemetryLimits())
    delivery.bind()
    token = MARKER.set("turn value")
    try:
        assert delivery.submit(packet(0))
        assert MARKER.get() == "turn value"
    finally:
        MARKER.reset(token)
    assert seen == ["unset"]
    assert await drain(delivery)


async def test_async_selection_is_closed_unawaited_and_fails_open():
    class Async(ListAuditSink):
        def __init__(self) -> None:
            super().__init__(capacity=8)
            self.made: list[CoroutineType[Any, Any, bool]] = []

        async def answer(self) -> bool:
            return False

        def accepts_audit(self, *, context, kind, detail):  # as an `async def` would
            coroutine = self.answer()
            self.made.append(coroutine)
            return coroutine

    sink = Async()
    delivery = AuditDelivery(sink, TelemetryLimits())
    delivery.bind()
    assert delivery.submit(packet(0))
    (coroutine,) = sink.made
    assert coroutine.cr_frame is None  # closed, so no never-awaited warning
    assert await drain(delivery)
    assert (delivery.stats.selection_failed, len(sink.records)) == (1, 1)


async def test_a_declined_record_counts_only_as_declined_after_close_or_repeated():
    sink = Selective(lambda context, kind, detail: not detail["declined"])
    delivery = AuditDelivery(sink, TelemetryLimits())
    delivery.bind()
    assert not delivery.submit(packet(0, declined=True))
    assert not delivery.submit(packet(0, declined=True))
    assert await drain(delivery)
    assert not delivery.submit(packet(1, declined=True))
    stats = delivery.stats
    assert (stats.declined, stats.duplicates, stats.dropped_closed) == (3, 0, 0)
    assert stats.undelivered == 0


async def test_selecting_double_declines_and_counts():
    sink = SelectingAuditSink(
        capacity=8, accept=lambda context, kind, detail: not detail["declined"]
    )
    assert isinstance(sink, SelectiveAuditSink)
    delivery = AuditDelivery(sink, TelemetryLimits())
    delivery.bind()
    assert not delivery.submit(packet(0, declined=True))
    assert delivery.submit(packet(1))
    assert await drain(delivery)
    assert (sink.accepted, sink.declined) == (1, 1)
    assert [record.context.event_id for record in sink.records] == ["1"]
    with pytest.raises(TypeError, match="audit_selection_not_bool"):
        SelectingAuditSink(capacity=1, accept=lambda *_: 1).accepts_audit(  # type: ignore[arg-type,return-value]
            context=packet(0).context, kind="authorization", detail={}
        )
