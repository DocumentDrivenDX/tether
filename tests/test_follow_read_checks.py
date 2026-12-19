"""A replayed event asks read_session once for each distinct question, and never reuses one."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from types import SimpleNamespace
from typing import Any, cast

import pytest
from tether_web_api import ApiSettings
from tether_web_api.auth import AuthContext
from tether_web_api.routes.events import _generate_stream

from tether import Tether
from tether.context.testing import fabricated_context
from tether.engine import Engine
from tether.history.jsonl import JsonlHistory
from tether.history.messages import MessageHistoryAdapter
from tether.models.testing import ScriptedModel
from tether.stores.jsonl import JsonlSessionStore
from tether.stores.memory import MemoryFiles
from tether.testing.telemetry import ListAuditSink
from tether.types.client import Change, EntriesAppended
from tether.types.execution import Actor, Decision, ExecutionDenied
from tether.types.storage import SessionInit, SessionPatch

pytestmark = pytest.mark.anyio

CHANGES = 50  # each change replays as two events: SessionUpdated, then EntriesAppended


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Policy:
    def __init__(self) -> None:
        self.allowed = True
        self.reads = 0
        self.deny_after: int | None = None

    async def authorize(self, request):
        if request.action == "read_session":
            self.reads += 1
            if self.deny_after is not None and self.reads > self.deny_after:
                self.allowed = False
        return Decision(allowed=self.allowed, reason="allowed" if self.allowed else "denied")


@pytest.fixture
async def replay(limits, client_limits):
    files = MemoryFiles()
    store, history = await JsonlSessionStore.open(files), await JsonlHistory.open(files)
    policy, sink = Policy(), ListAuditSink(capacity=8192)
    engine = Engine(
        **fabricated_context(),
        model=ScriptedModel([]),
        history=MessageHistoryAdapter(history),
        history_provider=history,
        model_limits=limits,
        policy=policy,
        audit=sink,
    )
    actor = Actor(id="owner")
    # A queue that holds the whole replay, so no `Lagged` diagnostic is mixed into the count.
    room = client_limits.model_copy(update={"follower_queue_size": 4 * CHANGES})
    app = Tether(engine=engine, store=store, history=history, limits=room, resume="off")
    await app.__aenter__()
    session = await store.create(actor.id, SessionInit(ref="fabricated"))
    start = await store.watermark(actor.id)
    for index in range(CHANGES):
        await store.update(session.id, actor.id, SessionPatch(title=f"Fabricated {index}"))
    yield SimpleNamespace(
        app=app,
        engine=engine,
        policy=policy,
        sink=sink,
        actor=actor,
        session=session,
        start=start,
        last=await store.watermark(actor.id),
    )
    assert await app.aclose()


def changes(stream: AsyncIterator[Change]) -> AsyncGenerator[Change, None]:
    return cast(AsyncGenerator[Change, None], stream)


async def read_all(h, *, session_id: str | None) -> int:
    count = 0
    stream = h.app.client(h.actor).follow(session_id=session_id, since=h.start)
    async with aclosing(changes(stream)) as values:
        async for value in values:
            count += 1
            if isinstance(value, EntriesAppended) and value.seq == h.last:
                return count
    raise AssertionError("follow ended before the last change")


async def collect(h, received: list[Change]) -> None:
    stream = h.app.client(h.actor).follow(session_id=h.session.id, since=h.start)
    async with aclosing(changes(stream)) as values:
        async for value in values:
            received.append(value)


def client_gates(h) -> int:
    return sum(
        1
        for record in h.sink.records
        if record.kind == "authorization" and record.detail.get("origin") == "client"
    )


async def test_session_follow_asks_once_for_each_replayed_event(replay):
    h = replay
    before = h.policy.reads
    events = await read_all(h, session_id=h.session.id)
    assert events == 2 * CHANGES
    # One check to open the feed, then one for each event sent. Before this change: two for
    # each event, the feed's and the item's, although both asked the same question.
    assert h.policy.reads - before == 1 + events
    assert await h.app.aclose()
    # Each check still has its own audit record.
    assert client_gates(h) == h.policy.reads


async def test_owner_follow_asks_the_feed_and_the_session_for_each_event(replay):
    h = replay
    before = h.policy.reads
    events = await read_all(h, session_id=None)
    assert events == 2 * CHANGES
    # Two different questions: the owner's feed, and the session the event belongs to.
    assert h.policy.reads - before == 1 + 2 * events


async def test_a_refusal_mid_replay_stops_the_next_event_and_is_not_reused(replay):
    h = replay
    h.policy.deny_after = h.policy.reads + 1 + 7  # the opening check, then seven events
    received: list[Change] = []
    with pytest.raises(ExecutionDenied):
        await collect(h, received)
    assert len(received) == 7
    # A later follow asks again; the earlier refusal is not carried over.
    h.policy.allowed, h.policy.deny_after = True, None
    asked = h.policy.reads
    assert await read_all(h, session_id=h.session.id) == 2 * CHANGES
    assert h.policy.reads - asked == 1 + 2 * CHANGES


class Request:
    async def is_disconnected(self) -> bool:
        return False


class Authenticator:
    def __init__(self, actor: Actor) -> None:
        self.actor = actor
        self.calls = 0

    async def actor_for(self, request: Any) -> Actor:
        self.calls += 1
        return self.actor


async def sse(h, settings: ApiSettings, *, stop_at: int | None = None) -> list[bytes]:
    authenticator = Authenticator(h.actor)
    auth = AuthContext(authenticator, h.app.client, timeout_seconds=30)
    stream = h.app.client(h.actor).follow(session_id=h.session.id, since=h.start)
    frames: list[bytes] = []
    generator = _generate_stream(
        cast(Any, Request()), stream, auth, h.actor, settings, h.session.id
    )
    async with aclosing(cast(AsyncGenerator[bytes, None], generator)) as output:
        async for frame in output:
            frames.append(frame)
            if f"id: {h.last}\n".encode() in frame or len(frames) == stop_at:
                break
    return frames


@pytest.mark.parametrize("batch", [1, 16, 128])
async def test_sse_replay_asks_once_per_event_plus_once_per_batch(replay, batch):
    h = replay
    before = h.policy.reads
    frames = await sse(h, ApiSettings(event_batch_limit=batch, heartbeat_seconds=30))
    events = len(frames)
    assert events == 2 * CHANGES
    # The follow loop asks once to open and once for each event. The route's batch check is
    # one snapshot, which asks twice (before and after its read), after every `batch` frames;
    # the last frame's check has not run when the reader stops.
    batches = (events - 1) // batch
    assert h.policy.reads - before == 1 + events + 2 * batches
    # Before this change: two checks in the follow loop and a two-check snapshot before every
    # frame, four for each event, plus the same batch checks.
    assert (h.policy.reads - before - 1) / events <= 1 + 2 / batch


async def test_sse_refusal_withholds_the_next_frame_without_a_per_frame_snapshot(replay):
    h = replay
    h.policy.deny_after = h.policy.reads + 1 + 5  # the opening check, then five events
    frames = await sse(h, ApiSettings(event_batch_limit=128, heartbeat_seconds=30))
    # The follow loop's own check refuses the sixth event; the stream ends without it.
    assert len(frames) == 5
    assert all(b"Fabricated" in frame or b"entries_appended" in frame for frame in frames)


async def test_sse_stream_still_rechecks_identity_before_each_frame(replay):
    h = replay
    authenticator = Authenticator(h.actor)
    auth = AuthContext(authenticator, h.app.client, timeout_seconds=30)
    stream = h.app.client(h.actor).follow(session_id=h.session.id, since=h.start)
    generator = _generate_stream(
        cast(Any, Request()), stream, auth, h.actor, ApiSettings(), h.session.id
    )
    seen = 0
    async with aclosing(cast(AsyncGenerator[bytes, None], generator)) as output:
        async for _ in output:
            seen += 1
            if seen == 6:
                break
    assert authenticator.calls >= seen


async def settle(h) -> None:
    """Let any task that reads ahead of the writer run until it stops asking."""
    last = -1
    while last != h.policy.reads:
        last = h.policy.reads
        for _ in range(50):
            await asyncio.sleep(0)


@pytest.mark.parametrize("followed", [True, False], ids=["session", "owner"])
@pytest.mark.parametrize("batch", [1, 128])
async def test_a_slow_reader_gets_no_frame_after_revocation(replay, followed, batch):
    h = replay
    session_id = h.session.id if followed else None
    auth = AuthContext(Authenticator(h.actor), h.app.client, timeout_seconds=30)
    stream = h.app.client(h.actor).follow(session_id=session_id, since=h.start)
    settings = ApiSettings(event_batch_limit=batch, heartbeat_seconds=30)
    generator = _generate_stream(cast(Any, Request()), stream, auth, h.actor, settings, session_id)
    after = 0
    async with aclosing(cast(AsyncGenerator[bytes, None], generator)) as output:
        async for frame in output:
            if h.policy.allowed:
                await settle(h)  # the reader pauses after its first frame
                h.policy.allowed = False  # read_session is revoked meanwhile
            else:
                after += 1
            if f"id: {h.last}\n".encode() in frame:
                break  # the whole replay went out; a stream left open would only idle
    assert after == 0


class Gated:
    """A follow whose next event arrives only when the test releases it."""

    def __init__(self, events: list[object]) -> None:
        self.events = events
        self.release = asyncio.Event()

    def __aiter__(self):
        return self

    async def __anext__(self):
        await self.release.wait()
        self.release.clear()
        if not self.events:
            raise StopAsyncIteration
        return self.events.pop(0)

    async def aclose(self) -> None:
        pass


async def first_event(h) -> Change:
    stream = h.app.client(h.actor).follow(session_id=h.session.id, since=h.start)
    async with aclosing(changes(stream)) as values:
        return await anext(values)


async def test_an_event_that_arrives_during_a_heartbeat_is_asked_about_again(replay):
    h = replay
    gated = Gated([await first_event(h)])
    auth = AuthContext(Authenticator(h.actor), h.app.client, timeout_seconds=30)
    settings = ApiSettings(event_batch_limit=128, heartbeat_seconds=0.01)
    generator = _generate_stream(cast(Any, Request()), gated, auth, h.actor, settings, h.session.id)
    frames: list[bytes] = []
    async with aclosing(cast(AsyncGenerator[bytes, None], generator)) as output:
        async for frame in output:
            frames.append(frame)
            if len(frames) == 1:
                # While the reader holds the heartbeat, the event arrives (its follow check
                # already answered) and access is revoked. Its frame must be asked about again.
                gated.release.set()
                await settle(h)
                h.policy.allowed = False
    assert frames == [b": heartbeat\n\n"]
