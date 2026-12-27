"""Public owner-bound Client reads against the actual Agent and selected history."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from test_gated_execution import DemoTool, final, proposal

from tether import Tether
from tether.context.testing import fabricated_context
from tether.engine import Engine
from tether.history.jsonl import JsonlHistory
from tether.history.messages import MessageHistoryAdapter
from tether.models.testing import ScriptedModel
from tether.stores.jsonl import JsonlRoot, JsonlSessionStore
from tether.stores.memory import MemoryFiles
from tether.types.client import OfferedTool, ReadLimit, UnknownModelCall
from tether.types.execution import (
    Actor,
    AgentSpec,
    Answer,
    AuthzRequest,
    Decision,
    ExecutionDenied,
    HistoryRef,
)
from tether.types.history import HistoryValue
from tether.types.storage import IntegrityError, SessionInit, SessionQuery, UnknownSession

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class CurrentPolicy:
    def __init__(self):
        self.read, self.payload = True, True

    async def authorize(self, request: AuthzRequest) -> Decision:
        allowed = (
            self.read
            if request.action == "read_session"
            else self.payload
            if request.action == "read_call_payload"
            else True
        )
        return Decision(allowed=allowed, reason="allowed" if allowed else "denied")


@pytest.fixture(params=["memory", "jsonl"])
async def harness(request, tmp_path, limits, client_limits):
    root = None if request.param == "memory" else await JsonlRoot.open(tmp_path)
    files = root or MemoryFiles()
    store, history = await JsonlSessionStore.open(files), await JsonlHistory.open(files)
    actor, tool, policy = Actor(id="owner"), DemoTool(), CurrentPolicy()
    spec = AgentSpec(
        id="demo",
        version="1",
        title="Demo",
        instructions="Fabricated",
        model="demo",
        tools=(tool.name,),
    )
    model = ScriptedModel([proposal(), final()])
    engine = Engine(
        **fabricated_context(),
        model=model,
        history=MessageHistoryAdapter(history),
        history_provider=history,
        model_limits=limits,
        tools=(tool,),
        specs=(spec,),
        policy=policy,
    )
    session = await store.create(
        actor.id, SessionInit(ref="fabricated", title="Fabricated", settings={"approval": "manual"})
    )
    async with Tether(
        engine=engine,
        store=store,
        history=history,
        limits=client_limits,
        resume="off" if root is None else "report",
    ) as app:
        async with store.turn(session.id, actor.id, turn_id="initial") as log:
            result = await engine.run_turn(actor, log, "Fabricated request", spec=spec)
        assert result.stop_reason == "confirmation_required"
        yield SimpleNamespace(
            app=app,
            client=app.client(actor),
            actor=actor,
            session=session,
            store=store,
            history=history,
            engine=engine,
            model=model,
            tool=tool,
            policy=policy,
        )
    assert app.drained
    if root is not None:
        assert await root.aclose()


async def test_public_metadata_and_hydrated_pending_do_not_write_journal(harness):
    h = harness
    client, sid = h.client, h.session.id
    before = await client.snapshot(sid)
    assert before.view.pending.arguments is None
    assert (await client.get(sid)).summary.id == sid
    assert (await client.list()).items[0].id == sid
    assert (await client.find("fabricated")).id == sid
    assert not (await client.effects(sid)).items
    page = await client.history(sid)
    assert len(page.items) == 2
    assert all(slot.value.status == "ready" for slot in page.items)
    pending = await client.pending(sid)
    assert pending.arguments == {"count": 3, "label": "fabricated-default"}
    assert pending.history_status == "ready"
    assert (
        pending.args_digest
        == h.engine._runs[sid].executor.pending[pending.invocation_id].args_digest
    )
    assert not h.tool.calls
    assert len(h.model.requests) == 1
    assert await client.snapshot(sid) == before


async def test_call_detail_preserves_attempt_phases_and_can_deny_only_payload(harness, monkeypatch):
    h, sid = harness, harness.session.id
    calls = [
        e.facts["model_call_id"]
        for e in (await h.client.entries(sid)).items
        if e.kind == "model_call"
    ]
    details = await h.client.call_detail(sid, calls)
    assert len(details) == 1
    assert details[0].status == "ready"
    assert len(details[0].observations) == 2
    assert len(details[0].receipts) == 1
    assert details[0].receipt == details[0].receipts[0]
    assert details[0].observations[-1].source_locator["receipt_index"] == "0"
    original = h.history.read
    reads = 0

    async def counted(refs, *, actor):
        nonlocal reads
        reads += 1
        return await original(refs, actor=actor)

    monkeypatch.setattr(h.history, "read", counted)
    with pytest.raises(UnknownModelCall):
        await h.client.call_detail(sid, [*calls, "unknown"])
    assert reads == 0
    h.policy.payload = False
    denied = await h.client.call_detail(sid, calls)
    assert denied[0].identity == details[0].identity
    assert denied[0].receipts == details[0].receipts
    assert denied[0].status == "denied"
    assert all(v.record is None for v in denied[0].observations)
    assert reads == 0
    assert (await h.client.history(sid)).items[0].value.status == "ready"


async def test_current_read_policy_and_owner_scope_cover_every_read(harness):
    h, sid = harness, harness.session.id
    other = h.app.client(Actor(id="other"))
    with pytest.raises(UnknownSession):
        await other.get(sid)
    with pytest.raises(UnknownSession):
        await other.get("missing")
    with pytest.raises(ExecutionDenied):
        await other.list(SessionQuery(owner=h.actor.id))
    h.policy.read = False
    for operation in (
        lambda: h.client.get(sid),
        lambda: h.client.snapshot(sid),
        lambda: h.client.pending(sid),
        lambda: h.client.entries(sid),
        lambda: h.client.history(sid),
        lambda: h.client.effects(sid),
        h.client.list,
    ):
        with pytest.raises(ExecutionDenied, match="policy_denied"):
            await operation()


async def test_tool_listing_returns_pinned_metadata_without_writing_journal(harness):
    h, sid = harness, harness.session.id
    before = await h.client.snapshot(sid)
    requests = len(h.model.requests)
    listing = await h.client.tools(sid)
    pinned = h.engine.registry.tools[h.tool.name]
    assert (listing.spec_id, listing.spec_version) == ("demo", "1")
    assert listing.registry_generation == h.engine.registry.generation
    assert listing.items == (
        OfferedTool(
            name="write",
            version="1",
            description="Fabricated write.",
            effect="effectful",
            replay="unsafe",
            always_ask=False,
            model_visible=True,
            tool_digest=pinned.sha256,
        ),
    )
    assert set(listing.items[0].model_dump()) == set(OfferedTool.model_fields)
    assert "input_schema" not in str(listing.model_dump(mode="json"))
    assert not h.tool.calls
    assert len(h.model.requests) == requests
    assert await h.client.snapshot(sid) == before


async def test_tool_listing_requires_current_read_and_known_owned_session(harness):
    h, sid = harness, harness.session.id
    with pytest.raises(UnknownSession):
        await h.client.tools("missing")
    with pytest.raises(UnknownSession):
        await h.app.client(Actor(id="other")).tools(sid)
    h.policy.read = False
    with pytest.raises(ExecutionDenied, match="policy_denied"):
        await h.client.tools(sid)


async def test_missing_or_corrupt_sources_are_explicit_not_empty_messages(harness, monkeypatch):
    h, sid = harness, harness.session.id

    async def missing(refs, *, actor):
        return tuple(HistoryValue(ref=r, status="missing") for r in refs)

    monkeypatch.setattr(h.history, "read", missing)
    page = await h.client.history(sid)
    assert all(slot.value.status == "missing" for slot in page.items)
    pending = await h.client.pending(sid)
    assert pending.arguments is None
    assert pending.history_status == "missing"
    assert (await h.client.entries(sid)).items


@pytest.mark.parametrize(
    "status", ["pending", "partial", "ambiguous", "unavailable", "denied", "unsupported"]
)
async def test_external_source_readiness_keeps_metadata_without_disclosing_content(
    harness, monkeypatch, status
):
    h, sid = harness, harness.session.id
    entries_before = await h.client.entries(sid)
    calls = [
        entry.facts["model_call_id"] for entry in entries_before.items if entry.kind == "model_call"
    ]
    original = h.history.read

    async def controlled_source(refs, *, actor):
        values = await original(refs, actor=actor)
        return tuple(
            value.model_copy(
                update={
                    "status": status,
                    "reason": "fabricated_source_state",
                    "source_locator": {"source": "fabricated"},
                }
            )
            for value in values
        )

    monkeypatch.setattr(h.history, "read", controlled_source)
    page = await h.client.history(sid)
    assert page.items
    assert all(slot.value.status == status and slot.value.record is None for slot in page.items)
    detail = (await h.client.call_detail(sid, calls))[0]
    assert detail.status == status
    assert detail.observations
    assert all(value.status == status and value.record is None for value in detail.observations)
    assert detail.receipts
    assert (await h.client.entries(sid)) == entries_before
    assert not h.tool.calls


@pytest.mark.parametrize(
    ("fault", "expected"),
    [("duplicate", "integrity_error"), ("wrong_ref", "integrity_error"), ("outage", "unavailable")],
)
async def test_external_source_malformed_results_keep_journal_metadata(
    harness, monkeypatch, fault, expected
):
    h, sid = harness, harness.session.id
    entries_before = await h.client.entries(sid)
    calls = [
        entry.facts["model_call_id"] for entry in entries_before.items if entry.kind == "model_call"
    ]
    original = h.history.read

    async def faulty_source(refs, *, actor):
        if fault == "outage":
            raise TimeoutError("fabricated outage")
        values = await original(refs, actor=actor)
        if fault == "duplicate":
            return (*values, *values)
        return tuple(
            value.model_copy(update={"ref": value.ref.model_copy(update={"key": "wrong"})})
            for value in values
        )

    monkeypatch.setattr(h.history, "read", faulty_source)
    page = await h.client.history(sid)
    assert page.items
    assert all(slot.value.status == expected and slot.value.record is None for slot in page.items)
    detail = (await h.client.call_detail(sid, calls))[0]
    assert detail.status == expected
    assert all(value.status == expected and value.record is None for value in detail.observations)
    assert detail.receipts
    assert (await h.client.entries(sid)) == entries_before
    assert not h.tool.calls


async def test_delayed_source_and_shared_provider_request_id_keep_attempts_distinct(
    harness, monkeypatch
):
    h, sid = harness, harness.session.id
    pending = await h.client.pending(sid)
    handle = await h.client.confirm(sid, pending.invocation_id, Answer(approved=True))
    assert handle is not None
    assert (await handle.result()).stop_reason == "final"
    entries_before = await h.client.entries(sid)
    call_ids = [
        entry.facts["model_call_id"] for entry in entries_before.items if entry.kind == "model_call"
    ]
    assert len(call_ids) == 2
    assert len(set(call_ids)) == 2
    original_details = await h.client.call_detail(sid, call_ids)
    assert len(original_details) == 2
    first_refs = {value.ref for value in original_details[0].observations}
    second_refs = {value.ref for value in original_details[1].observations}
    assert first_refs
    assert second_refs
    assert first_refs.isdisjoint(second_refs)
    original = h.history.read
    delayed = True

    async def source(refs, *, actor):
        values = await original(refs, actor=actor)
        assert refs[0] in first_refs or refs[0] in second_refs
        invocation = "first" if refs[0] in first_refs else "second"
        return tuple(
            value.model_copy(
                update={
                    "status": "pending" if delayed and invocation == "first" else "ready",
                    "record": None if delayed and invocation == "first" else value.record,
                    "reason": "fabricated_lag" if delayed and invocation == "first" else None,
                    "source_locator": {
                        "request_id": "shared-provider-request",
                        "invocation_id": invocation,
                    },
                }
            )
            for value in values
        )

    monkeypatch.setattr(h.history, "read", source)
    observed = await h.client.call_detail(sid, call_ids)
    assert [detail.status for detail in observed] == ["pending", "ready"]
    assert {
        value.source_locator["request_id"] for detail in observed for value in detail.observations
    } == {"shared-provider-request"}
    assert {value.source_locator["invocation_id"] for value in observed[0].observations} == {
        "first"
    }
    assert {value.source_locator["invocation_id"] for value in observed[1].observations} == {
        "second"
    }
    assert all(value.record is None for value in observed[0].observations)
    requests_before = len(h.model.requests)
    delayed = False
    ready = await h.client.call_detail(sid, call_ids)
    assert [detail.status for detail in ready] == ["ready", "ready"]
    assert len(h.model.requests) == requests_before
    assert (await h.client.entries(sid)) == entries_before
    assert len(h.tool.calls) == 1


@pytest.mark.parametrize(
    ("retry_hint", "expected"),
    [
        (0.25, "pending"),
        (-0.25, "unavailable"),
        (float("nan"), "unavailable"),
        (float("inf"), "unavailable"),
    ],
)
async def test_source_retry_hint_is_finite_before_client_disclosure(
    harness, monkeypatch, retry_hint, expected
):
    h, sid = harness, harness.session.id
    entries_before = await h.client.entries(sid)
    call_ids = [
        entry.facts["model_call_id"] for entry in entries_before.items if entry.kind == "model_call"
    ]
    original = h.history.read

    async def source(refs, *, actor):
        values = await original(refs, actor=actor)
        return tuple(
            value.model_copy(
                update={"status": "pending", "record": None, "retry_after_seconds": retry_hint}
            )
            for value in values
        )

    monkeypatch.setattr(h.history, "read", source)
    page = await h.client.history(sid)
    assert page.items
    assert all(slot.value.status == expected and slot.value.record is None for slot in page.items)
    detail = (await h.client.call_detail(sid, call_ids))[0]
    assert detail.status == expected
    assert all(value.status == expected and value.record is None for value in detail.observations)
    if expected == "pending":
        assert all(slot.value.retry_after_seconds == retry_hint for slot in page.items)
    else:
        assert all(slot.value.retry_after_seconds is None for slot in page.items)
    assert (await h.client.entries(sid)) == entries_before
    assert not h.tool.calls


async def test_accepted_history_link_uses_replacement_and_never_falls_back(harness, monkeypatch):
    h, sid = harness, harness.session.id
    entries = (await h.client.entries(sid)).items
    source = next(entry for entry in entries if entry.kind == "message" and entry.history_ref)
    original = source.history_ref
    assert original is not None
    value = (await h.history.read((original,), actor=h.actor))[0]
    assert value.record is not None
    replacement = await h.history.put(
        actor=h.actor, session_id=sid, key="fabricated-replacement", record=value.record
    )
    linked = await h.client.link_history(
        sid, source.index, original, replacement, key="fabricated-link"
    )
    assert linked.kind == "history_linked"
    assert (
        await h.client.link_history(sid, source.index, original, replacement, key="fabricated-link")
        == linked
    )
    page = await h.client.history(sid, start=source.index, limit=1)
    assert page.items[0].value.ref == replacement
    assert page.items[0].value.record == value.record
    read = h.history.read

    async def missing(refs, *, actor):
        if tuple(refs) == (replacement,):
            return (HistoryValue(ref=replacement, status="unavailable", reason="source_outage"),)
        return await read(refs, actor=actor)

    monkeypatch.setattr(h.history, "read", missing)
    page = await h.client.history(sid, start=source.index, limit=1)
    assert page.items[0].value.ref == replacement
    assert page.items[0].value.status == "unavailable"
    assert page.items[0].value.record is None


async def test_history_link_refuses_changed_content_without_a_journal_fact(harness):
    h, sid = harness, harness.session.id
    source = next(
        entry
        for entry in (await h.client.entries(sid)).items
        if entry.kind == "message" and entry.history_ref
    )
    original = source.history_ref
    assert original is not None
    value = (await h.history.read((original,), actor=h.actor))[0]
    assert value.record is not None
    assert value.record.message is not None
    changed = value.record.model_copy(
        update={"message": value.record.message.model_copy(update={"content": "Changed"})}
    )
    replacement = await h.history.put(
        actor=h.actor, session_id=sid, key="fabricated-changed", record=changed
    )
    count = (await h.client.get(sid)).summary.entry_count
    with pytest.raises(ValueError, match="history_link_equivalence"):
        await h.client.link_history(
            sid, source.index, original, replacement, key="fabricated-rejected-link"
        )
    assert (await h.client.get(sid)).summary.entry_count == count


async def test_history_link_chain_refuses_a_cycle_before_acceptance(harness):
    h, sid = harness, harness.session.id
    source = next(
        entry
        for entry in (await h.client.entries(sid)).items
        if entry.kind == "message" and entry.history_ref
    )
    original = source.history_ref
    assert original is not None
    value = (await h.history.read((original,), actor=h.actor))[0]
    assert value.record is not None
    first = await h.history.put(
        actor=h.actor, session_id=sid, key="fabricated-chain-first", record=value.record
    )
    second = await h.history.put(
        actor=h.actor, session_id=sid, key="fabricated-chain-second", record=value.record
    )
    await h.client.link_history(sid, source.index, original, first, key="first-link")
    await h.client.link_history(sid, source.index, first, second, key="second-link")
    count = (await h.client.get(sid)).summary.entry_count
    with pytest.raises(IntegrityError, match="history_link_cycle"):
        await h.client.link_history(sid, source.index, second, original, key="cycle-link")
    assert (await h.client.get(sid)).summary.entry_count == count
    page = await h.client.history(sid, start=source.index, limit=1)
    assert page.items[0].value.ref == second
    third = await h.history.put(
        actor=h.actor, session_id=sid, key="fabricated-chain-third", record=value.record
    )
    await h.client.link_history(sid, source.index, original, third, key="third-link")
    page = await h.client.history(sid, start=source.index, limit=1)
    assert page.items[0].value.ref == third


async def test_history_link_rebinds_call_detail_observation_without_changing_receipt(harness):
    h, sid = harness, harness.session.id
    entries = (await h.client.entries(sid)).items
    call_id = next(e.facts["model_call_id"] for e in entries if e.kind == "model_call")
    source = next(
        entry
        for entry in entries
        if entry.kind == "model_receipt" and entry.facts.get("history_ref")
    )
    original = HistoryRef.model_validate(source.facts["history_ref"])
    value = (await h.history.read((original,), actor=h.actor))[0]
    assert value.record is not None
    replacement = await h.history.put(
        actor=h.actor, session_id=sid, key="fabricated-call-replacement", record=value.record
    )
    before = (await h.client.call_detail(sid, [call_id]))[0]
    await h.client.link_history(
        sid, source.index, original, replacement, key="fabricated-call-link"
    )
    after = (await h.client.call_detail(sid, [call_id]))[0]
    assert after.receipts == before.receipts
    assert after.identity == before.identity
    assert after.observations[-1].ref == replacement
    assert after.observations[-1].record == value.record


async def test_linked_pending_source_survives_old_content_outage_on_approval(harness, monkeypatch):
    h, sid = harness, harness.session.id
    source = next(
        entry
        for entry in (await h.client.entries(sid)).items
        if entry.kind == "message" and entry.call_manifest and entry.history_ref
    )
    original = source.history_ref
    assert original is not None
    value = (await h.history.read((original,), actor=h.actor))[0]
    assert value.record is not None
    replacement = await h.history.put(
        actor=h.actor, session_id=sid, key="fabricated-pending-replacement", record=value.record
    )
    await h.client.link_history(
        sid, source.index, original, replacement, key="fabricated-pending-link"
    )
    read = h.history.read

    async def old_missing(refs, *, actor):
        if tuple(refs) == (original,):
            return (HistoryValue(ref=original, status="unavailable", reason="old_source_gone"),)
        return await read(refs, actor=actor)

    monkeypatch.setattr(h.history, "read", old_missing)
    pending = await h.client.pending(sid)
    assert pending is not None
    assert pending.history_status == "ready"
    result = await h.client.confirm(sid, pending.invocation_id, Answer(approved=True))
    assert result is not None
    assert (await result.result()).stop_reason == "final"
    assert len(h.tool.calls) == 1


async def test_history_page_pins_links_before_a_concurrent_rebinding(harness, monkeypatch):
    h, sid = harness, harness.session.id
    messages = [
        entry
        for entry in (await h.client.entries(sid)).items
        if entry.kind == "message" and entry.history_ref
    ]
    assert len(messages) >= 2
    first, second = messages[:2]
    assert first.history_ref is not None
    assert second.history_ref is not None
    value = (await h.history.read((second.history_ref,), actor=h.actor))[0]
    assert value.record is not None
    replacement = await h.history.put(
        actor=h.actor,
        session_id=sid,
        key="fabricated-concurrent-replacement",
        record=value.record,
    )
    read = h.history.read
    linked = False

    async def concurrent(refs, *, actor):
        nonlocal linked
        if tuple(refs) == (first.history_ref,) and not linked:
            linked = True
            await h.client.link_history(
                sid,
                second.index,
                second.history_ref,
                replacement,
                key="fabricated-concurrent-link",
            )
        return await read(refs, actor=actor)

    monkeypatch.setattr(h.history, "read", concurrent)
    page = await h.client.history(sid)
    assert linked
    original_slot = next(slot for slot in page.items if slot.entry_index == second.index)
    assert original_slot.value.ref == second.history_ref
    later = await h.client.history(sid)
    replacement_slot = next(slot for slot in later.items if slot.entry_index == second.index)
    assert replacement_slot.value.ref == replacement


async def test_revocation_during_provider_read_never_delivers_cached_content(harness, monkeypatch):
    h, sid = harness, harness.session.id
    original = h.history.read

    async def revoke(refs, *, actor):
        values = await original(refs, actor=actor)
        h.policy.read = False
        return values

    monkeypatch.setattr(h.history, "read", revoke)
    with pytest.raises(ExecutionDenied):
        await h.client.history(sid)


async def test_changed_tool_and_read_bounds_refuse_without_dispatch(harness):
    h, sid = harness, harness.session.id
    h.tool.version = "2"
    pending = await h.client.pending(sid)
    assert pending.arguments is None
    assert pending.history_status == "unsupported"
    for limit in (0, -1, True, 101):
        with pytest.raises(ReadLimit):
            await h.client.entries(sid, limit=limit)
    with pytest.raises(ReadLimit):
        await h.client.history(sid, start=-1)
    with pytest.raises(ReadLimit):
        await h.client.call_detail(sid, "arbitrary-provider-id")
    assert not h.tool.calls


async def test_mislabeled_exchange_cannot_bypass_payload_permission(harness, monkeypatch):
    from tether.types.canonical import digest
    from tether.types.execution import HistoryRef, NewEntry
    from tether.types.history import HistoryRecord

    h, sid = harness, harness.session.id
    record = HistoryRecord(kind="model_exchange", request={"fabricated": "wire"})
    ref = HistoryRef(
        provider="fabricated",
        owner=h.actor.id,
        session_id=sid,
        key="malformed",
        codec="tether-history-v1",
        kind="message",
        sha256=digest(record.model_dump(mode="json")),
    )
    async with h.store.turn(sid, h.actor.id, turn_id="fault") as log:
        await log.append([NewEntry(kind="message", history_ref=ref)])
    h.policy.payload = False

    async def bad_provider(refs, *, actor):
        return tuple(HistoryValue(ref=r, status="ready", record=record) for r in refs)

    monkeypatch.setattr(h.history, "read", bad_provider)
    page = await h.client.history(sid)
    assert page.items[-1].value.status == "integrity_error"
    assert page.items[-1].value.record is None


@pytest.mark.parametrize("read_kind", ["calls", "history"])
async def test_payload_revocation_redacts_the_entire_assembled_page(
    harness, monkeypatch, read_kind
):
    from tether.types.execution import NewEntry

    h, sid = harness, harness.session.id
    calls = [
        e.facts["model_call_id"]
        for e in (await h.client.entries(sid)).items
        if e.kind == "model_call"
    ]
    original_details = await h.client.call_detail(sid, calls)
    if read_kind == "history":
        async with h.store.turn(sid, h.actor.id, turn_id="exchange-slots") as log:
            await log.append(
                [
                    NewEntry(kind="message", history_ref=v.ref)
                    for v in original_details[0].observations
                ]
            )
    original = h.history.read
    reads = 0

    async def revoke_later(refs, *, actor):
        nonlocal reads
        values = await original(refs, actor=actor)
        if refs[0].kind == "model_exchange":
            reads += 1
            if reads == 2:
                h.policy.payload = False
        return values

    monkeypatch.setattr(h.history, "read", revoke_later)
    if read_kind == "calls":
        details = await h.client.call_detail(sid, calls)
        assert details[0].identity == original_details[0].identity
        assert details[0].receipts == original_details[0].receipts
        assert details[0].status == "denied"
        values = details[0].observations
    else:
        page = await h.client.history(sid)
        assert page.items[0].value.status == "ready"
        values = tuple(slot.value for slot in page.items if slot.value.ref.kind == "model_exchange")
    assert reads == 2
    assert not h.policy.payload
    assert all(v.status == "denied" and v.record is None for v in values)


async def test_provider_mutation_after_verification_cannot_change_disclosed_content(
    harness, monkeypatch
):
    h, sid = harness, harness.session.id
    retained = []
    original_read, original_authorize = h.history.read, h.policy.authorize
    changed = False

    async def retain(refs, *, actor):
        values = await original_read(refs, actor=actor)
        retained.extend(values)
        return values

    async def mutate(request):
        nonlocal changed
        for value in retained:
            record = value.record
            if record is not None and record.message is not None and record.message.tool_calls:
                record.message.tool_calls[0].arguments["count"] = "999"
                changed = True
        return await original_authorize(request)

    monkeypatch.setattr(h.history, "read", retain)
    monkeypatch.setattr(h.policy, "authorize", mutate)
    page = await h.client.history(sid)
    assert changed
    calls = page.items[-1].value.record.message.tool_calls
    assert calls[0].arguments["count"] == "3"
