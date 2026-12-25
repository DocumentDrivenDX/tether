"""Public HistoryProvider conformance (CONTRACT-005 Conformance and Qualification)."""

import asyncio
import math
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import uuid4

from tether.types import Message
from tether.types.canonical import digest
from tether.types.execution import Actor, EntryConflict, ExecutionDenied, HistoryRef
from tether.types.history import HistoryProvider, HistoryRecord, HistoryValue
from tether.types.storage import StoreError

from .types import ConformanceFailure, HistoryFactory, HistoryFixture, SuiteReport, require

KINDS = frozenset({"message", "model_exchange", "summary"})
ABSENT = frozenset({"missing", "pending", "unavailable"})
CHECKS = (
    "history_ref_identity",
    "history_idempotent_put",
    "history_conflict",
    "history_copied_content",
    "history_owner_isolation",
    "history_session_scope",
    "history_explicit_states",
    "history_unknown_codec",
    "history_provider_isolation",
    "history_component_selector",
    "history_digest_mismatch",
    "history_batch_order",
    "history_read_bound",
    "history_credentials",
)
REQUIRED_EXTERNAL = (
    "stored_record_corruption",
    "torn_write_recovery",
    "concurrent_writer_refusal",
    "read_byte_bounds",
    "partial_component_availability",
    "pending_unavailable_ambiguous_sources",
    "exchange_binding_correlation",
)


class FabricatedCredential:
    """Credential double whose every rendering is a marker the provider must never persist."""

    def __init__(self) -> None:
        self.marker = "-".join(("fabricated", "credential", uuid4().hex))

    async def authorization(self) -> str | None:
        return self.marker

    def __repr__(self) -> str:
        return self.marker

    __str__ = __repr__


@dataclass(frozen=True)
class Written:
    ref: HistoryRef
    record: HistoryRecord


def samples(coverage: frozenset[str]) -> dict[str, HistoryRecord]:
    records = {
        "message": HistoryRecord(
            kind="message", message=Message(role="user", content="Fabricated message.")
        ),
        "summary": HistoryRecord(kind="summary", summary="Fabricated summary."),
        "model_exchange": HistoryRecord(
            kind="model_exchange",
            request={"items": ["fabricated request"], "nested": {"count": 1}},
            response={"text": "Fabricated response."},
        ),
    }
    return {kind: records[kind] for kind in sorted(coverage)}


def valid_state(value: HistoryValue, ref: HistoryRef, expected: HistoryRecord | None) -> None:
    require(value.ref == ref, "history_batch_order")
    if value.retry_after_seconds is not None:
        require(math.isfinite(value.retry_after_seconds), "history_explicit_states")
    if value.status == "ready":
        require(value.record is not None, "history_explicit_states")
        record = value.record
        if record is not None:
            require(record.kind == ref.kind, "history_digest_mismatch")
            require(digest(record.model_dump(mode="json")) == ref.sha256, "history_digest_mismatch")
            require(expected is None or record == expected, "history_digest_mismatch")
    elif value.status != "partial":
        require(value.record is None, "history_explicit_states")


async def read_one(
    provider: HistoryProvider, ref: HistoryRef, actor: Actor, expected: HistoryRecord | None = None
) -> HistoryValue:
    values = await provider.read((ref,), actor=actor)
    require(len(values) == 1, "history_batch_order")
    valid_state(values[0], ref, expected)
    return values[0]


async def copied(
    provider: HistoryProvider, ref: HistoryRef, actor: Actor, pristine: HistoryRecord
) -> None:
    values = await provider.read((ref,), actor=actor)
    require(len(values) == 1 and values[0].record == pristine, "history_copied_content")


async def write(
    h: HistoryFixture, actor: Actor, sid: str, kind: str, record: HistoryRecord
) -> Written:
    provider, pristine = h.provider, record.model_copy(deep=True)
    key = "fabricated-" + kind
    ref = await provider.put(actor=actor, session_id=sid, key=key, record=record)
    require(
        (ref.provider, ref.key, ref.owner, ref.session_id, ref.kind, ref.component)
        == (provider.id, key, actor.id, sid, kind, "record"),
        "history_ref_identity",
    )
    require(ref.sha256 == digest(pristine.model_dump(mode="json")), "history_ref_identity")
    again = await asyncio.gather(
        *(provider.put(actor=actor, session_id=sid, key=key, record=pristine) for _ in range(3))
    )
    require(all(other == ref for other in again), "history_idempotent_put")
    other = HistoryRecord(kind="summary", summary="Fabricated conflicting content.")
    try:
        await provider.put(actor=actor, session_id=sid, key=key, record=other)
    except EntryConflict:
        pass
    else:
        raise ConformanceFailure("history_conflict")
    value = await read_one(provider, ref, actor, pristine)
    require(value.status == "ready", "history_conflict")
    if isinstance(record.request, dict):
        record.request["fabricated_mutation"] = True
    await copied(provider, ref, actor, pristine)
    if value.record is not None and isinstance(value.record.request, dict):
        value.record.request["fabricated_mutation"] = True
    await copied(provider, ref, actor, pristine)
    return Written(ref, pristine)


async def ownership(h: HistoryFixture, actor: Actor, written: Written) -> None:
    provider, foreign, ref = h.provider, h.foreign, written.ref
    denied = await read_one(provider, ref, foreign)
    require(denied.status == "denied", "history_owner_isolation")
    forged = ref.model_copy(update={"owner": foreign.id})
    require(
        (await read_one(provider, forged, foreign)).status != "ready", "history_owner_isolation"
    )
    require((await read_one(provider, forged, actor)).status != "ready", "history_owner_isolation")
    other = HistoryRecord(kind="summary", summary="Fabricated foreign content.")
    try:
        theirs = await provider.put(
            actor=foreign, session_id=ref.session_id, key=ref.key, record=other
        )
    except (EntryConflict, ExecutionDenied):
        theirs = None
    if theirs is not None:
        require(theirs.owner == foreign.id, "history_owner_isolation")
        require(
            (await read_one(provider, theirs, actor)).status == "denied",
            "history_owner_isolation",
        )
    value = await read_one(provider, ref, actor, written.record)
    require(value.status == "ready", "history_owner_isolation")
    moved = ref.model_copy(update={"session_id": "fabricated-other-" + uuid4().hex})
    require((await read_one(provider, moved, actor)).status != "ready", "history_session_scope")


async def selectors(h: HistoryFixture, actor: Actor, written: Written) -> None:
    provider, ref = h.provider, written.ref
    unknown = ref.model_copy(update={"codec": "fabricated-unknown-codec-v0"})
    require(
        (await read_one(provider, unknown, actor)).status == "unsupported", "history_unknown_codec"
    )
    elsewhere = ref.model_copy(update={"provider": "fabricated-other-provider"})
    require(
        (await read_one(provider, elsewhere, actor)).status != "ready",
        "history_provider_isolation",
    )
    for component in ("request", "response", "assistant", "summary"):
        broadened = ref.model_copy(update={"component": component})
        require(
            (await read_one(provider, broadened, actor)).status != "ready",
            "history_component_selector",
        )
    kinds = sorted(KINDS - {ref.kind})
    shifted = ref.model_copy(update={"kind": kinds[0]})
    require((await read_one(provider, shifted, actor)).status != "ready", "history_digest_mismatch")
    tampered = ref.model_copy(update={"sha256": digest({"fabricated": uuid4().hex})})
    require(
        (await read_one(provider, tampered, actor)).status == "integrity_error",
        "history_digest_mismatch",
    )


async def absent(h: HistoryFixture, actor: Actor, written: Written) -> HistoryRef:
    ref = written.ref.model_copy(update={"key": "fabricated-never-written-" + uuid4().hex})
    status = (await read_one(h.provider, ref, actor)).status
    if h.provider.capabilities.delivery == "immediate":
        require(status == "missing", "history_explicit_states")
    else:
        require(status in ABSENT, "history_explicit_states")
    return ref


async def batches(
    h: HistoryFixture, actor: Actor, written: Sequence[Written], gap: HistoryRef
) -> None:
    provider = h.provider
    require(await provider.read((), actor=actor) == (), "history_batch_order")
    first, last = written[0], written[-1]
    foreign = first.ref.model_copy(update={"owner": h.foreign.id})
    refs = (last.ref, gap, first.ref, foreign, last.ref, first.ref)
    expected = (last.record, None, first.record, None, last.record, first.record)
    values = await provider.read(refs, actor=actor)
    require(len(values) == len(refs), "history_batch_order")
    for value, ref, record in zip(values, refs, expected, strict=True):
        valid_state(value, ref, record)
        alone = await read_one(provider, ref, actor, record)
        require(value.status == alone.status, "history_batch_order")


async def bounded(h: HistoryFixture, actor: Actor, written: Written) -> None:
    require(h.read_limit > 0, "history_read_bound")
    refs = (written.ref,) * h.read_limit
    values = await h.provider.read(refs, actor=actor)
    require(len(values) == h.read_limit, "history_read_bound")
    require(all(v.status == "ready" for v in values), "history_read_bound")
    try:
        await h.provider.read((*refs, written.ref), actor=actor)
    except (StoreError, ValueError):
        return
    raise ConformanceFailure("history_read_bound")


def credential_free(
    marker: str, refs: Sequence[HistoryRef], values: Sequence[HistoryValue]
) -> None:
    rendered = [ref.model_dump_json() for ref in refs] + [v.model_dump_json() for v in values]
    require(all(marker not in text for text in rendered), "history_credentials")


async def exercise(h: HistoryFixture, sid: str) -> tuple[Written, ...]:
    capabilities = h.provider.capabilities
    require(capabilities.writable, "history_writable_fixture")
    require(bool(capabilities.coverage) and capabilities.coverage <= KINDS, "history_coverage")
    require(h.actor.id != h.foreign.id, "history_fixture_actors")
    probe = FabricatedCredential()
    actor = h.actor.model_copy(update={"credential": probe})
    records = samples(capabilities.coverage)
    written = tuple([await write(h, actor, sid, kind, record) for kind, record in records.items()])
    await ownership(h, actor, written[0])
    for item in written:
        await selectors(h, actor, item)
    gap = await absent(h, actor, written[0])
    await batches(h, actor, written, gap)
    await bounded(h, actor, written[0])
    values = await h.provider.read(tuple(w.ref for w in written), actor=actor)
    credential_free(probe.marker, [w.ref for w in written], values)
    return written


async def history_provider_suite(
    factory: HistoryFactory, *, timeout_seconds: float = 30
) -> SuiteReport:
    if not 0 < timeout_seconds < float("inf"):
        raise ValueError("conformance_timeout_invalid")
    sid = "fabricated-history-" + uuid4().hex
    async with asyncio.timeout(timeout_seconds):
        async with factory() as h:
            capabilities = h.provider.capabilities.model_copy(deep=True)
            written = await exercise(h, sid)
        durable = capabilities.durability != "none"
        if durable:
            async with factory() as reopened:
                for item in written:
                    value = await read_one(reopened.provider, item.ref, reopened.actor, item.record)
                    require(value.status == "ready", "history_durable_reopen")
    return SuiteReport(
        suite="history_provider",
        capabilities=capabilities.model_dump(mode="json"),
        checks=CHECKS + (("history_durable_reopen",) if durable else ()),
        required_external=REQUIRED_EXTERNAL + (("restart_faults",) if durable else ()),
    )
