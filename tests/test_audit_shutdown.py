"""A closing host never loses queued audit records silently."""

from __future__ import annotations

import asyncio

import pytest
from pydantic import ValidationError
from test_public_host_ownership import settings

from tether.client import Actor, ClientHost, ClientPorts, TelemetryLimits
from tether.client.testing import scripted_model

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class HeldSink:
    """Hold the first delivery until the test releases it or the host cancels it."""

    def __init__(self, error=None):
        self.entered, self.release = asyncio.Event(), asyncio.Event()
        self.error, self.delivered = error, 0

    async def emit(self, *, context, kind, detail):
        self.entered.set()
        await self.release.wait()
        if self.error is not None:
            raise self.error
        self.delivered += 1


async def host_with_queue(sink, client_limits, limits, *, telemetry_limits=None, **bounds):
    host = await ClientHost.from_ports(
        settings(scripted_model([]), client_limits.model_copy(update=bounds), limits),
        ports=ClientPorts(audit=sink, telemetry_limits=telemetry_limits),
    )
    client = host.client(Actor(id="owner"))
    for index in range(3):
        await client.create(spec="demo", title=f"Fabricated {index}")
    return host


def reports(caplog):
    return [r.getMessage() for r in caplog.records if "audit_records_undelivered" in r.message]


async def test_close_reports_the_audit_records_it_could_not_deliver(client_limits, limits, caplog):
    sink = HeldSink()
    host = await host_with_queue(sink, client_limits, limits, shutdown_timeout_seconds=0.05)
    await sink.entered.wait()
    before = host.audit_stats
    queued = before.pending + before.active
    assert before.pending > 0
    assert before.undelivered == 0
    assert await host.aclose() is False
    # Storage still drains, so its owner can release it; the loss stays visible beside it.
    assert await host.wait_closed() is True
    assert await host.aclose() is False
    assert sink.delivered == 0
    assert host.audit_stats.undelivered == queued
    assert reports(caplog) == [f"audit_records_undelivered count={queued}"]


async def test_close_delivers_queued_audit_records_before_it_reports_success(
    client_limits, limits, caplog
):
    sink = HeldSink()
    host = await host_with_queue(sink, client_limits, limits)
    await sink.entered.wait()
    assert host.audit_stats.pending > 0
    closing = asyncio.create_task(host.aclose())
    sink.release.set()
    assert await closing is True
    assert host.audit_stats.undelivered == 0
    assert sink.delivered == host.audit_stats.enqueued
    assert reports(caplog) == []


@pytest.mark.parametrize(
    ("telemetry_limits", "delivers"),
    [
        (None, False),
        (TelemetryLimits(delivery_timeout_seconds=20, shutdown_timeout_seconds=20), True),
    ],
    ids=["defaults", "raised"],
)
async def test_raised_telemetry_limits_let_a_slow_sink_finish_on_close(
    client_limits, limits, telemetry_limits, delivers
):
    class SlowSink:
        received = 0

        async def emit(self, *, context, kind, detail):
            if self.received == 0:
                await asyncio.sleep(1.2)  # Longer than both one-second defaults.
            self.received += 1

    sink = SlowSink()
    host = await host_with_queue(sink, client_limits, limits, telemetry_limits=telemetry_limits)
    assert await host.aclose() is delivers
    assert await host.wait_closed() is True
    stats = host.audit_stats
    assert (stats.undelivered == 0) is delivers
    assert (sink.received == stats.enqueued) is delivers


@pytest.mark.parametrize("name", ["delivery_timeout_seconds", "shutdown_timeout_seconds"])
@pytest.mark.parametrize("value", [0, float("inf")])
async def test_telemetry_limits_stay_positive_and_finite(name, value):
    with pytest.raises(ValidationError):
        TelemetryLimits(**{name: value})


async def test_records_the_sink_itself_refuses_do_not_fail_the_close(client_limits, limits, caplog):
    sink = HeldSink(RuntimeError("fabricated refusal"))
    sink.release.set()
    host = await host_with_queue(sink, client_limits, limits)
    assert await host.aclose() is True
    assert host.audit_stats.failed == host.audit_stats.enqueued > 0
    assert host.audit_stats.undelivered == 0
    assert reports(caplog) == []


async def test_close_without_an_audit_observer_is_unchanged(client_limits, limits, caplog):
    host = await host_with_queue(None, client_limits, limits)
    assert await host.aclose() is True
    assert await host.wait_closed() is True
    assert host.audit_stats.disabled
    assert host.audit_stats.undelivered == 0
    assert reports(caplog) == []
