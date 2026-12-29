"""The public HistoryProvider suite runs shipped providers and rejects broken fabricated ones."""

from contextlib import asynccontextmanager

import pytest
from functional_watchdog import MAX_FUNCTIONAL_WATCHDOG_MS
from postgres_support import database as database
from postgres_support import postgres_server as postgres_server

from tether.history.jsonl import CODEC, JsonlHistory
from tether.stores.jsonl import JsonlRoot
from tether.stores.jsonl.shared_history import SharedJsonlHistory
from tether.stores.memory import MemoryFiles
from tether.stores.postgres import DatabaseRoot, PostgresHistory
from tether.testing.conformance import (
    ConformanceFailure,
    HistoryFixture,
    history_provider_suite,
)
from tether.types.execution import Actor, EntryConflict
from tether.types.history import HistoryValue
from tether.types.storage import StorageLimits

pytestmark = pytest.mark.anyio

LIMITS = StorageLimits(page_limit=8)
TIMEOUT = MAX_FUNCTIONAL_WATCHDOG_MS / 1000.0


@pytest.fixture
def anyio_backend():
    return "asyncio"


def fixture(provider):
    return HistoryFixture(
        provider, Actor(id="fabricated-owner"), Actor(id="fabricated-other"), LIMITS.page_limit
    )


@pytest.mark.parametrize("backend", ["memory", "jsonl"])
async def test_public_history_suite_runs_jsonl_history(backend, tmp_path):
    @asynccontextmanager
    async def factory():
        files = (
            await JsonlRoot.open(tmp_path, limits=LIMITS)
            if backend == "jsonl"
            else MemoryFiles(LIMITS)
        )
        try:
            yield fixture(await JsonlHistory.open(files))
        finally:
            assert await files.aclose()

    report = await history_provider_suite(factory, timeout_seconds=TIMEOUT)
    assert "history_owner_isolation" in report.checks
    assert ("history_durable_reopen" in report.checks) == (backend == "jsonl")
    assert "torn_write_recovery" in report.required_external


async def test_public_history_suite_runs_shared_jsonl_history(tmp_path):
    @asynccontextmanager
    async def factory():
        history = await SharedJsonlHistory.open(tmp_path, limits=LIMITS)
        try:
            yield fixture(history)
        finally:
            assert await history.aclose()

    report = await history_provider_suite(factory, timeout_seconds=TIMEOUT)
    assert "history_durable_reopen" in report.checks


async def test_public_history_suite_runs_postgres_history(database):
    h = database

    @asynccontextmanager
    async def factory():
        root = await DatabaseRoot.open(h.source, actor=h.actor, schema=h.schema, limits=LIMITS)
        try:
            yield HistoryFixture(
                PostgresHistory(root), h.actor, Actor(id="fabricated-other"), LIMITS.page_limit
            )
        finally:
            assert await root.aclose()

    report = await history_provider_suite(factory, timeout_seconds=TIMEOUT)
    assert "history_durable_reopen" in report.checks
    assert {actor.id for actor, _ in h.calls} >= {h.actor.id, "fabricated-other"}


async def test_eventual_history_may_report_an_absent_key_as_pending():
    class EventualHistory(JsonlHistory):
        def __init__(self, files):
            super().__init__(files)
            self.capabilities = self.capabilities.model_copy(update={"delivery": "eventual"})

        async def _read(self, ref, actor):
            value = await super()._read(ref, actor)
            if value.status == "missing":
                return value.model_copy(update={"status": "pending", "retry_after_seconds": 1.0})
            return value

    @asynccontextmanager
    async def factory():
        yield fixture(await EventualHistory.open(MemoryFiles(LIMITS)))

    report = await history_provider_suite(factory, timeout_seconds=TIMEOUT)
    assert report.capabilities["delivery"] == "eventual"


class LeakingHistory(JsonlHistory):
    async def _read(self, ref, actor):
        return await super()._read(ref, Actor(id=ref.owner))


class OverwritingHistory(JsonlHistory):
    async def put(self, *, actor, session_id, key, record):
        try:
            return await super().put(actor=actor, session_id=session_id, key=key, record=record)
        except EntryConflict:
            self._index.pop((actor.id, session_id, key))
            return await super().put(actor=actor, session_id=session_id, key=key, record=record)


class DroppingHistory(JsonlHistory):
    async def read(self, refs, *, actor):
        values = await super().read(refs, actor=actor)
        return tuple(value for value in values if value.status == "ready")


class GuessingHistory(JsonlHistory):
    async def _read(self, ref, actor):
        value = await super()._read(ref.model_copy(update={"codec": CODEC}), actor)
        return value.model_copy(update={"ref": ref})


class SessionlessHistory(JsonlHistory):
    async def _read(self, ref, actor):
        for (owner, _, key), (stored, offset) in self._index.items():
            if (owner, key) == (actor.id, ref.key) == (ref.owner, ref.key) and ref.codec == CODEC:
                value = await self._load(stored, offset)
                return value.model_copy(update={"ref": ref})
        return await super()._read(ref, actor)


class UnverifiedHistory(JsonlHistory):
    async def _read(self, ref, actor):
        found = self._index.get((actor.id, ref.session_id, ref.key))
        scoped = (ref.owner, ref.provider, ref.codec, ref.component)
        if found is None or scoped != (actor.id, self.id, CODEC, "record"):
            return await super()._read(ref, actor)
        value = await self._load(found[0], found[1])
        return value.model_copy(update={"ref": ref})


class UnboundedHistory(JsonlHistory):
    async def read(self, refs, *, actor):
        return tuple([await self._read(ref, actor) for ref in refs])


class CredentialLeakingHistory(JsonlHistory):
    async def _read(self, ref, actor):
        value = await super()._read(ref, actor)
        return value.model_copy(update={"source_locator": {"caller": str(actor.credential)}})


class FabricatingHistory(JsonlHistory):
    cached = None

    async def _read(self, ref, actor):
        value = await super()._read(ref, actor)
        if value.status == "missing":
            return HistoryValue(ref=ref, status="missing", record=self.cached)
        self.cached = value.record
        return value


class SharingHistory(JsonlHistory):
    async def put(self, *, actor, session_id, key, record):
        ref = await super().put(actor=actor, session_id=session_id, key=key, record=record)
        self.shared = getattr(self, "shared", {})
        self.shared.setdefault(ref, record)
        return ref

    async def _read(self, ref, actor):
        value = await super()._read(ref, actor)
        shared = getattr(self, "shared", {}).get(ref)
        if value.status == "ready" and shared is not None:
            return value.model_copy(update={"record": shared})
        return value


@pytest.mark.parametrize(
    ("provider", "check"),
    [
        (LeakingHistory, "history_owner_isolation"),
        (OverwritingHistory, "history_conflict"),
        (DroppingHistory, "history_batch_order"),
        (GuessingHistory, "history_unknown_codec"),
        (SessionlessHistory, "history_session_scope"),
        (UnverifiedHistory, "history_digest_mismatch"),
        (UnboundedHistory, "history_read_bound"),
        (CredentialLeakingHistory, "history_credentials"),
        (FabricatingHistory, "history_explicit_states"),
        (SharingHistory, "history_copied_content"),
    ],
)
async def test_testkit_rejects_nonconforming_history_providers(provider, check):
    @asynccontextmanager
    async def factory():
        files = MemoryFiles(LIMITS)
        try:
            yield fixture(await provider.open(files))
        finally:
            assert await files.aclose()

    with pytest.raises(ConformanceFailure, match=f"^{check}$"):
        await history_provider_suite(factory, timeout_seconds=TIMEOUT)


async def test_testkit_refuses_an_unbounded_timeout():
    @asynccontextmanager
    async def factory():
        yield fixture(await JsonlHistory.open(MemoryFiles(LIMITS)))

    with pytest.raises(ValueError, match="conformance_timeout_invalid"):
        await history_provider_suite(factory, timeout_seconds=float("inf"))
