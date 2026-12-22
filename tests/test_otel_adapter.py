"""Loopback, export-boundary, and deadline proofs for the otel extra."""

from __future__ import annotations

import asyncio
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from typing import Any, cast

import pytest
from opentelemetry import trace
from opentelemetry.metrics import NoOpMeter
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.trace import (
    NonRecordingSpan,
    SpanContext,
    Status,
    StatusCode,
    TraceFlags,
    TraceState,
    use_span,
)
from pydantic import BaseModel, JsonValue
from test_gated_execution import Harness

from tether.adapters.otel import LocalOtlpProfile, ShutdownReport
from tether.types import ModelResponse, ToolCall
from tether.types.canonical import digest
from tether.types.execution import Effect, Replay, ToolContext

_MARKER = "privatepromptmarker"
_TRACE_MARKER = "privatetracestate"
_TOOL_MARKER = "PRIVATE_TOOL_ARGUMENT_AND_RESULT"
_REFUSED = (
    ("https-remote", "https://collector.example/v1/traces"),
    ("http-remote", "http://collector.example:4318/v1/traces"),
    ("public-address", "http://203.0.113.10:4318/v1/traces"),
    ("localhost-name", "http://localhost:4318/v1/traces"),
    ("dotted-name", "http://127.0.0.1.example:4318/v1/traces"),
    ("https-loopback", "https://127.0.0.1:4318/v1/traces"),
    ("mapped-loopback", "http://[::ffff:127.0.0.1]:4318/v1/traces"),
    ("remote-ipv6", "http://[2001:db8::1]:4318/v1/traces"),
    ("unspecified", "http://0.0.0.0:4318/v1/traces"),
    ("userinfo", f"http://user:{_MARKER}@127.0.0.1:4318/v1/traces"),
    ("query", f"http://127.0.0.1:4318/v1/traces?token={_MARKER}"),
    ("fragment", f"http://127.0.0.1:4318/v1/traces#{_MARKER}"),
    ("port-range", "http://127.0.0.1:65536/v1/traces"),
    ("port-text", "http://127.0.0.1:nope/v1/traces"),
    ("missing-port", "http://127.0.0.1/v1/traces"),
    ("other-path", "http://127.0.0.1:4318/other"),
)
_ACCEPTED = (
    "http://127.0.0.2:9/v1/traces",
    "http://[::1]:9/v1/traces",
    "HTTP://127.0.0.1:9/v1/traces",
    "http://127.0.0.1:9/",
)
_FIELDS = (
    ("tether.purpose", _MARKER, False),
    ("tether.purpose", "summary", True),
    ("tether.reason", "allowed", True),
    ("tether.reason", _MARKER, False),
    ("tether.action", "call_model", True),
    ("tether.action", _MARKER, False),
    ("tether.model_call_id", _MARKER, False),
    ("tether.model_call_id", "11111111-1111-1111-1111-111111111111", True),
    ("tether.input_tokens", _MARKER, False),
    ("tether.input_tokens", 3, True),
    ("tether.usage_complete", True, True),
    ("tether.usage_complete", _MARKER, False),
    ("prompt", _MARKER, False),
    ("tether.owner", "11111111-1111-1111-1111-111111111111", False),
    ("tether.principal", "22222222-2222-2222-2222-222222222222", False),
    ("tether.resource_digest", "ab" * 32, False),
    ("tether.args_digest", "cd" * 32, False),
    ("tether.tool_digest", "ef" * 32, False),
    ("tether.spec_digest", "12" * 32, False),
)


class _Receiver(ThreadingHTTPServer):
    address_family = socket.AF_INET

    def __init__(self, status: int = 200, host: str = "127.0.0.1") -> None:
        self.status = status
        self.bodies: list[bytes] = []
        self.request_headers: list[Mapping[str, str]] = []
        super().__init__((host, 0), _Handler)

    @property
    def endpoint(self) -> str:
        host = str(self.server_address[0])
        shown = f"[{host}]" if ":" in host else host
        return f"http://{shown}:{self.server_port}/v1/traces"


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        receiver = self.server
        if isinstance(receiver, _Receiver):
            receiver.bodies.append(body)
            receiver.request_headers.append(dict(self.headers.items()))
            self.send_response(receiver.status)
            if receiver.status == 302:
                self.send_header("Location", "http://203.0.113.10:9/v1/traces")
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        del format, args


class _Hold(ThreadingHTTPServer):
    def __init__(self, *, delay_headers: bool) -> None:
        self.delay_headers = delay_headers
        self.release = Event()
        self.headers_sent = Event()
        super().__init__(("127.0.0.1", 0), _HoldHandler)

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self.server_port}/v1/traces"


class _HoldHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        holder = self.server
        if not isinstance(holder, _Hold):
            return
        if holder.delay_headers and not holder.release.wait(2):
            return
        self.send_response(200)
        self.send_header("Content-Length", "1000000")
        self.end_headers()
        self.wfile.write(b"x")
        self.wfile.flush()
        holder.headers_sent.set()
        holder.release.wait(3)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


class _LiveExporter(SpanExporter):
    def __init__(self) -> None:
        self.release = Event()
        self.entered = Event()
        self.exports = 0

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        del spans
        self.exports += 1
        self.entered.set()
        self.release.wait()
        return SpanExportResult.SUCCESS


class _Args(BaseModel):
    label: str


class _QuietTool:
    name = "write"
    version = "1"
    description = "Fabricated write."
    input_model: type[BaseModel] = _Args
    requires: frozenset[str] = frozenset()
    model_visible = True
    always_ask = False
    effect: Effect = "read_only"
    replay: Replay = "safe"
    timeout_seconds: float | None = None
    definition_hash: str | None = None

    def __init__(self) -> None:
        self.traits: dict[str, JsonValue] = {}
        self.seen: list[dict[str, object]] = []

    def asks_first(self, ctx: ToolContext, args: BaseModel) -> bool:
        del ctx, args
        return False

    async def run(self, ctx: ToolContext, args: BaseModel) -> str:
        del ctx
        self.seen.append(args.model_dump())
        return _TOOL_MARKER


def _start(server: ThreadingHTTPServer) -> Thread:
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


def _stop(server: ThreadingHTTPServer, thread: Thread) -> None:
    if thread.ident is not None:
        server.shutdown()
    server.server_close()
    if thread.ident is not None:
        thread.join(timeout=2)


async def _shutdown(profile: LocalOtlpProfile) -> ShutdownReport:
    await profile.aclose()
    await asyncio.to_thread(profile._export_thread.join, 5)
    return await profile.aclose()


def _spans(bodies: list[bytes]) -> list[Any]:
    found: list[Any] = []
    for body in bodies:
        request = ExportTraceServiceRequest.FromString(body)
        found.extend(
            span
            for resource in request.resource_spans
            for scope in resource.scope_spans
            for span in scope.spans
        )
    return found


def _values(span: Any) -> dict[str, object]:
    found: dict[str, object] = {}
    for item in span.attributes:
        kind = item.value.WhichOneof("value")
        found[item.key] = getattr(item.value, kind) if kind else None
    return found


def _joined(bodies: list[bytes]) -> bytes:
    return b"".join(bodies)


@pytest.mark.parametrize(
    "endpoint",
    [endpoint for _, endpoint in _REFUSED],
    ids=[name for name, _ in _REFUSED],
)
def test_non_loopback_endpoints_are_refused(endpoint: str) -> None:
    with pytest.raises(ValueError, match=r"^local_otlp_endpoint_invalid$") as caught:
        LocalOtlpProfile(endpoint=endpoint)
    assert str(caught.value) == "local_otlp_endpoint_invalid"


def test_service_name_rejects_token_text_without_echoing_it() -> None:
    with pytest.raises(ValueError, match=r"^service_name_invalid$") as caught:
        LocalOtlpProfile(endpoint="http://127.0.0.1:9/v1/traces", service_name=_MARKER)
    assert _MARKER not in str(caught.value)


@pytest.mark.parametrize("endpoint", _ACCEPTED)
def test_literal_loopback_endpoints_are_accepted(endpoint: str) -> None:
    profile = LocalOtlpProfile(endpoint=endpoint)
    report = asyncio.run(_shutdown(profile))
    assert report.drained


def test_wrapper_setters_keep_closed_values() -> None:
    receiver = _Receiver()
    thread = _start(receiver)
    profile = LocalOtlpProfile(endpoint=receiver.endpoint, schedule_delay_seconds=30)
    try:
        found = asyncio.run(_exercise_setters(profile, receiver))
    finally:
        asyncio.run(_shutdown(profile))
        _stop(receiver, thread)
    assert found["tether.reason"] == "allowed"
    assert found["tether.purpose"] == "summary"
    assert found["tether.input_tokens"] == 3
    assert "prompt" not in found
    assert "response" not in found
    assert "tether.action" not in found
    assert "tool.arguments" not in found


async def _exercise_setters(profile: LocalOtlpProfile, receiver: _Receiver) -> dict[str, object]:
    with profile.tracer.start_as_current_span(
        "tether.model_call",
        attributes={
            "tether.reason": "allowed",
            "tether.purpose": "turn",
            "prompt": "hidden",
            "tool.arguments": "hidden",
        },
    ) as span:
        span.set_attribute("tether.action", _MARKER)
        span.set_attribute("tether.input_tokens", 3)
        profile.tracer.set_current_attribute("response", "hidden")
        profile.tracer.set_current_attribute("tether.purpose", "summary")
        assert span.ids is not None
    assert await profile.flush()
    return _values(_spans(receiver.bodies)[0])


@pytest.mark.parametrize(("field", "value", "kept"), _FIELDS)
def test_export_keeps_only_closed_attribute_values(field: str, value: object, kept: bool) -> None:
    receiver = _Receiver()
    thread = _start(receiver)
    profile = LocalOtlpProfile(endpoint=receiver.endpoint, schedule_delay_seconds=30)
    try:
        found = asyncio.run(_export_attribute(profile, receiver, field, value))
    finally:
        asyncio.run(_shutdown(profile))
        _stop(receiver, thread)
    assert (found.get(field) == value) is kept
    if isinstance(value, str):
        assert (value.encode() in _joined(receiver.bodies)) is kept


async def _export_attribute(
    profile: LocalOtlpProfile, receiver: _Receiver, field: str, value: object
) -> dict[str, object]:
    with profile.tracer.start_as_current_span("tether.model_call"):
        trace.get_current_span().set_attribute(field, cast(Any, value))
    assert await profile.flush()
    return _values(_spans(receiver.bodies)[0])


def test_export_rebuilds_name_status_events_tracestate_and_resource() -> None:
    receiver = _Receiver()
    thread = _start(receiver)
    profile = LocalOtlpProfile(endpoint=receiver.endpoint, schedule_delay_seconds=30)
    try:
        asyncio.run(_mutate_and_flush(profile))
        body = _joined(receiver.bodies)
        span = _spans(receiver.bodies)[0]
    finally:
        asyncio.run(_shutdown(profile))
        _stop(receiver, thread)
    assert _MARKER.encode() not in body
    assert _TRACE_MARKER.encode() not in body
    assert span.name == "tether.operation"
    assert span.status.message == "failed"
    assert not span.events
    assert span.trace_state == ""
    request = ExportTraceServiceRequest.FromString(body)
    keys = {item.key for item in request.resource_spans[0].resource.attributes}
    assert keys == {"service.name"}
    assert profile.stats.rejected > 0


async def _mutate_and_flush(profile: LocalOtlpProfile) -> None:
    profile._provider._update_resource(Resource({"secret.token": _MARKER}))
    parent = SpanContext(
        trace_id=0x10,
        span_id=0x20,
        is_remote=True,
        trace_flags=TraceFlags(TraceFlags.SAMPLED),
        trace_state=TraceState([("vendor", _TRACE_MARKER)]),
    )
    with (
        use_span(NonRecordingSpan(parent), end_on_exit=False),
        profile.tracer.start_as_current_span("tether.model_call"),
    ):
        sdk = trace.get_current_span()
        sdk.update_name("tether." + _MARKER)
        sdk.set_attribute("prompt", _MARKER)
        sdk.add_event("exception", {"exception.message": _MARKER})
        sdk.set_status(Status(StatusCode.ERROR, _MARKER))
    assert await profile.flush()


def test_fork_resource_refresh_is_stripped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_EXPERIMENTAL_RESOURCE_DETECTORS", "process")
    monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "fork.secret=FORK_RESOURCE_MARKER")
    receiver = _Receiver()
    thread = _start(receiver)
    key_path = tmp_path / "resource-keys"
    try:
        _fork_and_wait(receiver.endpoint, key_path, monkeypatch)
        body = _joined(receiver.bodies)
    finally:
        _stop(receiver, thread)
    raw = key_path.read_text(encoding="utf-8")
    assert "process.pid" in raw or "service.instance.id" in raw
    assert b"FORK_RESOURCE_MARKER" not in body
    assert b"process.pid" not in body
    request = ExportTraceServiceRequest.FromString(body)
    keys = {item.key for item in request.resource_spans[0].resource.attributes}
    assert keys == {"service.name"}


def _fork_and_wait(endpoint: str, key_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TETHER_OTEL_ENDPOINT", endpoint)
    monkeypatch.setenv("TETHER_OTEL_KEYS", str(key_path))
    proc = subprocess.Popen(  # noqa: S603 - fixed local Python command
        [sys.executable, "-c", _FORK_CHILD],
        start_new_session=True,
    )
    try:
        code = proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        _stop_group(proc)
        raise AssertionError("forked export did not finish") from None
    assert code == 0


def _stop_group(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


_FORK_CHILD = """
import os
from pathlib import Path
from tether.adapters.otel import LocalOtlpProfile
profile = LocalOtlpProfile(endpoint=os.environ["TETHER_OTEL_ENDPOINT"], schedule_delay_seconds=30)
key_path = Path(os.environ["TETHER_OTEL_KEYS"])
pid = os.fork()
if pid == 0:
    try:
        keys = sorted(str(key) for key in profile._provider.resource.attributes)
        key_path.write_text("\\n".join(keys), encoding="utf-8")
        with profile.tracer.start_as_current_span("tether.model_call"):
            pass
        if not profile._provider.force_flush():
            os._exit(1)
    except BaseException: os._exit(1)
    os._exit(0)
_pid, status = os.waitpid(pid, 0)
raise SystemExit(0 if status == 0 else 1)
"""


@pytest.mark.parametrize("status", [200, 302])
def test_export_pins_the_validated_address(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    receiver = _Receiver(status=status)
    proxy = _Receiver()
    thread = _start(receiver)
    proxy_thread = _start(proxy)
    lookups: list[object] = []
    _poison_resolver(monkeypatch, lookups)
    _poison_environment(monkeypatch, proxy)
    profile = LocalOtlpProfile(endpoint=receiver.endpoint, schedule_delay_seconds=30)
    try:
        report = asyncio.run(_flush_one(profile))
    finally:
        asyncio.run(_shutdown(profile))
        _stop(receiver, thread)
        _stop(proxy, proxy_thread)
    assert proxy.bodies == []
    assert lookups == [] or all(host in {"127.0.0.1", "::1"} for host in lookups)
    assert len(receiver.bodies) == 1
    assert all("AMBIENT_MARKER" not in str(item) for item in receiver.request_headers)
    if status == 200:
        assert report.delivered == 1
    else:
        assert report.failed == 1
        assert report.delivered == 0


def _poison_resolver(monkeypatch: pytest.MonkeyPatch, lookups: list[object]) -> None:
    original = socket.getaddrinfo

    def spy(host: str, port: int, *args: Any, **kwargs: Any) -> Any:
        lookups.append(host)
        if host not in {"127.0.0.1", "::1"}:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.10", port))]
        return original(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", spy)


def _poison_environment(monkeypatch: pytest.MonkeyPatch, proxy: _Receiver) -> None:
    proxy_url = f"http://127.0.0.1:{proxy.server_port}"
    monkeypatch.setenv("HTTP_PROXY", proxy_url)
    monkeypatch.setenv("HTTPS_PROXY", proxy_url)
    monkeypatch.setenv("ALL_PROXY", proxy_url)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://203.0.113.10:4318/v1/traces")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "=".join(("authorization", "AMBIENT_MARKER")))


async def _flush_one(profile: LocalOtlpProfile) -> Any:
    with profile.tracer.start_as_current_span("tether.model_call"):
        pass
    assert await profile.flush()
    return profile.stats


@pytest.mark.parametrize("delay_headers", [False, True])
def test_export_uses_one_deadline_and_skips_the_body(delay_headers: bool) -> None:
    holder = _Hold(delay_headers=delay_headers)
    thread = _start(holder)
    profile = LocalOtlpProfile(
        endpoint=holder.endpoint,
        export_timeout_seconds=0.3,
        schedule_delay_seconds=30,
    )
    try:
        elapsed, stats = asyncio.run(_timed_flush(profile))
    finally:
        holder.release.set()
        asyncio.run(_shutdown(profile))
        _stop(holder, thread)
    assert elapsed < 1.2
    if delay_headers:
        assert stats.failed == 1
    else:
        assert stats.delivered == 1
        assert holder.headers_sent.is_set()


async def _timed_flush(profile: LocalOtlpProfile) -> tuple[float, Any]:
    with profile.tracer.start_as_current_span("tether.model_call"):
        pass
    started = time.monotonic()
    assert await profile.flush(2)
    return time.monotonic() - started, profile.stats


def test_live_worker_after_join_is_not_drained() -> None:
    exporter = _LiveExporter()

    async def exercise() -> None:
        profile = LocalOtlpProfile(
            endpoint="http://127.0.0.1:9/v1/traces",
            shutdown_timeout_seconds=0.15,
            schedule_delay_seconds=0.01,
            batch_size=1,
            exporter=exporter,
        )
        try:
            with profile.tracer.start_as_current_span("tether.model_call"):
                pass
            assert exporter.entered.wait(2)
            report = await _shutdown(profile)
            assert profile._done.is_set()
            assert not profile._export_thread.is_alive()
            assert report.outstanding
            assert not report.drained
            assert report.stats.pending >= 1
            assert report.stats.dropped == 0
        finally:
            exporter.release.set()
            await _shutdown(profile)

    asyncio.run(exercise())


class _RecordingMeters:
    def __init__(self) -> None:
        self.names: list[str] = []

    def get_meter(self, name: str, *args: object, **kwargs: object) -> NoOpMeter:
        del args, kwargs
        self.names.append(name)
        return NoOpMeter(name)


def test_sdk_metrics_do_not_use_the_global_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_PYTHON_SDK_INTERNAL_METRICS_ENABLED", "true")
    recording = _RecordingMeters()
    monkeypatch.setattr("opentelemetry.sdk.trace.export.get_meter_provider", lambda: recording)
    monkeypatch.setattr("opentelemetry.metrics.get_meter_provider", lambda: recording)
    receiver = _Receiver()
    thread = _start(receiver)
    profile = LocalOtlpProfile(endpoint=receiver.endpoint, schedule_delay_seconds=30)
    try:
        asyncio.run(_flush_one(profile))
    finally:
        asyncio.run(_shutdown(profile))
        _stop(receiver, thread)
    assert recording.names == []
    assert _spans(receiver.bodies)


def test_timed_out_flush_keeps_one_owner() -> None:
    exporter = _LiveExporter()

    async def exercise() -> None:
        profile = LocalOtlpProfile(
            endpoint="http://127.0.0.1:9/v1/traces",
            schedule_delay_seconds=30,
            shutdown_timeout_seconds=0.2,
            exporter=exporter,
        )
        try:
            with profile.tracer.start_as_current_span("tether.model_call"):
                pass
            started = time.monotonic()
            flushes = [asyncio.create_task(profile.flush(0.3)) for _ in range(32)]
            await asyncio.sleep(0)
            loop = asyncio.get_running_loop()
            other: asyncio.Future[bool] = loop.create_future()
            executor_work = loop.run_in_executor(
                None, loop.call_soon_threadsafe, other.set_result, True
            )
            done, _pending = await asyncio.wait({other}, timeout=0.15)
            assert other in done
            await executor_work
            results = await asyncio.gather(*flushes)
            elapsed = time.monotonic() - started
            assert results == [False] * 32
            assert 0.25 <= elapsed < 1
            assert exporter.exports == 1
            again = time.monotonic()
            second = asyncio.create_task(profile.flush(0.1))
            _ready, _waiting = await asyncio.wait({second}, timeout=0.4)
            assert second.result() is False
            assert 0.08 <= time.monotonic() - again < 0.25
            assert exporter.exports == 1
            held = await profile.aclose()
            assert held.outstanding
            assert not held.drained
            exporter.release.set()
            finished = await profile.aclose()
            assert finished.drained
            assert not finished.outstanding
            assert exporter.exports == 1
        finally:
            exporter.release.set()
            await _shutdown(profile)

    asyncio.run(exercise())


def _hold_executor(release: Event, mark: Callable[[], None]) -> None:
    mark()
    release.wait()


def _foreign_loop(profile: LocalOtlpProfile, found: list[str]) -> None:
    for call in (profile.flush, profile.aclose):
        try:
            asyncio.run(call())
        except RuntimeError as exc:
            found.append(str(exc))


async def _close_on_full_executor(exporter: _LiveExporter, release: Event) -> None:
    profile = LocalOtlpProfile(
        endpoint="http://127.0.0.1:9/v1/traces",
        schedule_delay_seconds=30,
        shutdown_timeout_seconds=0.2,
        exporter=exporter,
    )
    loop, slots = asyncio.get_running_loop(), min(32, (os.cpu_count() or 1) + 4)
    arrived: list[None] = []
    opened = asyncio.Event()

    def mark() -> None:
        arrived.append(None)
        if len(arrived) >= slots:
            loop.call_soon_threadsafe(opened.set)

    _ = [loop.run_in_executor(None, _hold_executor, release, mark) for _i in range(slots)]
    try:
        await asyncio.wait_for(opened.wait(), 2)
        close_task = asyncio.create_task(profile.aclose())
        finished, _waiting = await asyncio.wait({close_task}, timeout=0.5)
        assert close_task in finished
        assert isinstance(close_task.result(), ShutdownReport)
        with profile.tracer.start_as_current_span("tether.model_call"):
            pass
        assert profile.stats.dropped >= 1
        assert exporter.exports == 0
        started = time.monotonic()
        assert await profile.flush(0.3) is False
        assert time.monotonic() - started < 0.1
        found: list[str] = []
        foreign = Thread(target=_foreign_loop, args=(profile, found), daemon=True)
        foreign.start()
        foreign.join(1)
        assert not foreign.is_alive()
        assert found == ["otel_loop_mismatch", "otel_loop_mismatch"]
    finally:
        release.set()


def test_close_drops_new_spans_while_the_executor_is_full() -> None:
    asyncio.run(_close_on_full_executor(_LiveExporter(), Event()))


def test_closed_owner_rejects_flush_and_close_returns() -> None:
    exporter = _LiveExporter()
    profile = LocalOtlpProfile(
        endpoint="http://127.0.0.1:9/v1/traces",
        schedule_delay_seconds=30,
        shutdown_timeout_seconds=0.2,
        exporter=exporter,
    )

    async def once() -> None:
        with profile.tracer.start_as_current_span("tether.model_call"):
            pass
        assert await profile.flush(0.05) is False

    async def twice() -> None:
        started = time.monotonic()
        with pytest.raises(RuntimeError, match="otel_loop_mismatch"):
            await profile.flush()
        early = await profile.aclose()
        assert time.monotonic() - started < 0.1
        assert early.outstanding
        assert not early.drained
        await asyncio.to_thread(profile._export_thread.join, 1)
        final = await profile.aclose()
        assert final.stats.sampled >= 1
        assert final is await profile.aclose()

    try:
        asyncio.run(once())
        asyncio.run(twice())
    finally:
        exporter.release.set()


class _V6Receiver(_Receiver):
    address_family = socket.AF_INET6


def test_ipv6_loopback_export() -> None:
    try:
        receiver = _V6Receiver(host="::1")
    except OSError:
        pytest.skip("::1 is not available")
    thread = _start(receiver)
    profile = LocalOtlpProfile(endpoint=receiver.endpoint, schedule_delay_seconds=30)
    try:
        asyncio.run(_flush_one(profile))
    finally:
        asyncio.run(_shutdown(profile))
        _stop(receiver, thread)
    assert _spans(receiver.bodies)


def test_engine_tool_turn_omits_arguments_and_results(limits: Any) -> None:
    receiver = _Receiver()
    thread = _start(receiver)
    profile = LocalOtlpProfile(endpoint=receiver.endpoint, schedule_delay_seconds=30)
    tool = _QuietTool()
    try:
        asyncio.run(_run_tool_turn(profile, limits, tool))
        body = _joined(receiver.bodies)
    finally:
        asyncio.run(_shutdown(profile))
        _stop(receiver, thread)
    spans = _spans(receiver.bodies)
    assert tool.seen
    assert tool.seen[0]["label"] == _TOOL_MARKER
    assert any(span.name in {"tether.tool_call", "tether.model_call"} for span in spans)
    assert _TOOL_MARKER.encode() not in body
    assert digest({"label": _TOOL_MARKER}).encode() not in body


async def _run_tool_turn(profile: LocalOtlpProfile, limits: Any, tool: _QuietTool) -> None:
    harness = Harness(limits, tracer=profile.tracer, tool=tool, script=_tool_script())
    try:
        result = await harness.run()
        assert result.stop_reason == "final"
        assert await profile.flush()
    finally:
        await harness.engine.aclose()


def _tool_script() -> list[ModelResponse]:
    call = ToolCall(id="call", name="write", arguments={"label": _TOOL_MARKER})
    done = ModelResponse(content="done", finish_reason="stop")
    return [ModelResponse(tool_calls=(call,), finish_reason="tool_calls"), done]


def test_core_imports_when_the_otel_sdk_is_absent() -> None:
    completed = subprocess.run(  # noqa: S603 - fixed local Python command
        [sys.executable, "-c", _ABSENT_SDK], check=False, capture_output=True, text=True
    )
    assert completed.returncode == 0, completed.stderr


_ABSENT_SDK = """
import importlib.abc, importlib.machinery, sys
class _Block(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname, path, target=None):
        blocked = ("opentelemetry.sdk", "opentelemetry.exporter")
        hit = any(fullname == name or fullname.startswith(name + ".") for name in blocked)
        return importlib.machinery.ModuleSpec(fullname, self) if hit else None
    def exec_module(self, module): raise ModuleNotFoundError(module.__name__)
sys.meta_path.insert(0, _Block()); import tether.client
try:
    import tether.adapters.otel
except ModuleNotFoundError as error:
    if "opentelemetry" not in str(error):
        raise SystemExit("unexpected import failure: " + str(error))
else: raise SystemExit("adapter imported without the SDK")
"""
