"""Loopback OTLP tracer. Closed span fields only; the endpoint is literal loopback."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from threading import Event, Lock, Thread
from types import TracebackType
from typing import Any, cast

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.metrics import NoOpMeterProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import Span as OtelSpan
from opentelemetry.trace import Status, StatusCode

from tether.adapters.otel.endpoint import LoopbackEndpoint, parse_loopback
from tether.adapters.otel.record import (
    project_attribute,
    project_span_name,
    project_status_description,
    sanitize_span,
)
from tether.adapters.otel.wire import post_status
from tether.types.telemetry import Span, TraceIds, Tracer, TraceScalar

_SERVICE_NAME = "tether"
_OBSERVE_GRACE_SECONDS = 0.05
_METERS = NoOpMeterProvider()


@dataclass(frozen=True)
class TelemetryStats:
    started: int
    sampled: int
    delivered: int
    failed: int
    pending: int
    dropped: int
    queue_capacity: int
    rejected: int = 0


@dataclass(frozen=True)
class ShutdownReport:
    drained: bool
    outstanding: bool
    stats: TelemetryStats


class _CountingExporter(SpanExporter):
    def __init__(self, delegate: SpanExporter) -> None:
        self._delegate = delegate
        self._lock = Lock()
        self.delivered = 0
        self.failed = 0

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        try:
            result = self._delegate.export(spans)
        except Exception:
            result = SpanExportResult.FAILURE
        with self._lock:
            if result is SpanExportResult.SUCCESS:
                self.delivered += len(spans)
            else:
                self.failed += len(spans)
        return result

    def shutdown(self) -> None:
        self._delegate.shutdown()

    def counts(self) -> tuple[int, int]:
        with self._lock:
            return self.delivered, self.failed

    def rejected(self) -> int:
        total = getattr(self._delegate, "rejected", 0)
        return total if type(total) is int else 0


class _LoopbackOtlpExporter(SpanExporter):
    def __init__(self, endpoint: LoopbackEndpoint, timeout: float) -> None:
        self._endpoint = endpoint
        self._timeout = timeout
        self._lock = Lock()
        self.rejected = 0

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        if not spans:
            return SpanExportResult.SUCCESS
        body, rejected = _export_body(spans)
        with self._lock:
            self.rejected += rejected
        try:
            status = post_status(self._endpoint, body, self._timeout)
        except (TimeoutError, OSError):
            return SpanExportResult.FAILURE
        if status == 200:
            return SpanExportResult.SUCCESS
        return SpanExportResult.FAILURE


class _CountingProcessor(SpanProcessor):
    def __init__(
        self,
        exporter: _CountingExporter,
        *,
        capacity: int,
        batch_size: int,
        delay_ms: int,
        timeout_ms: int,
    ) -> None:
        self._exporter = exporter
        self._capacity = capacity
        self._processor = BatchSpanProcessor(
            exporter,
            max_queue_size=capacity,
            max_export_batch_size=batch_size,
            schedule_delay_millis=delay_ms,
            export_timeout_millis=timeout_ms,
            meter_provider=_METERS,
        )
        self._lock = Lock()
        self._accepting = True
        self._refused = 0
        self.started = 0
        self.sampled = 0
        self.closed = False

    def note_started(self) -> None:
        with self._lock:
            self.started += 1

    def note_closed(self) -> None:
        with self._lock:
            self.closed = True

    def shutdown_bounded(self, timeout_ms: int) -> None:
        batch = cast(Any, self._processor)._batch_processor
        batch.shutdown(timeout_millis=timeout_ms)

    def worker_alive(self) -> bool:
        thread = cast(Any, self._processor)._batch_processor._worker_thread
        return bool(thread.is_alive())

    def stop_accepting(self) -> None:
        with self._lock:
            self._accepting = False

    def on_end(self, span: ReadableSpan) -> None:
        with self._lock:
            if not self._accepting:
                self._refused += 1
                return
            self.sampled += 1
        self._processor.on_end(span)

    def shutdown(self) -> None:
        self._processor.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._processor.force_flush(timeout_millis)

    def stats(self) -> TelemetryStats:
        with self._lock:
            started, sampled, closed = self.started, self.sampled, self.closed
            refused = self._refused
        delivered, failed = self._exporter.counts()
        remainder = max(0, sampled - delivered - failed)
        return TelemetryStats(
            started=started,
            sampled=sampled,
            delivered=delivered,
            failed=failed,
            pending=0 if closed else remainder,
            dropped=(remainder if closed else 0) + refused,
            queue_capacity=self._capacity,
            rejected=self._exporter.rejected(),
        )


class _OtelSpan:
    def __init__(self, span: OtelSpan) -> None:
        self._span = span
        self._ids = _span_ids(span)

    @property
    def ids(self) -> TraceIds | None:
        return self._ids

    @property
    def traceparent(self) -> str | None:
        return self._ids.traceparent if self._ids is not None else None

    def set_attribute(self, name: str, value: TraceScalar) -> None:
        safe = project_attribute(name, value)
        if safe is not None:
            self._span.set_attribute(name, safe)

    def error(self, reason: str) -> None:
        self._span.set_status(Status(StatusCode.ERROR, project_status_description(reason)))


class _OtelTracer(Tracer):
    def __init__(self, provider: TracerProvider, processor: _CountingProcessor) -> None:
        self._tracer = provider.get_tracer("tether", "0.4.2")
        self._processor = processor

    def start_as_current_span(
        self, name: str, *, attributes: Mapping[str, TraceScalar] | None = None
    ) -> AbstractContextManager[Span]:
        self._processor.note_started()
        return _SpanContext(
            self._tracer.start_as_current_span(
                project_span_name(name),
                attributes=_projected_attributes(attributes),
                record_exception=False,
                set_status_on_exception=False,
            )
        )

    def current_ids(self) -> TraceIds | None:
        return _span_ids(trace.get_current_span())

    def set_current_attribute(self, name: str, value: TraceScalar) -> None:
        span = trace.get_current_span()
        if span.is_recording():
            safe = project_attribute(name, value)
            if safe is not None:
                span.set_attribute(name, safe)


class _SpanContext:
    def __init__(self, manager: AbstractContextManager[OtelSpan]) -> None:
        self._manager = manager

    def __enter__(self) -> Span:
        span = self._manager.__enter__()
        return _OtelSpan(span)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        return bool(self._manager.__exit__(exc_type, exc, traceback))


class LocalOtlpProfile:
    """One non-global provider. A caller exporter replaces the loopback client."""

    def __init__(
        self,
        *,
        endpoint: str,
        service_name: str = _SERVICE_NAME,
        sample_ratio: float = 1.0,
        queue_capacity: int = 256,
        batch_size: int = 32,
        schedule_delay_seconds: float = 0.1,
        export_timeout_seconds: float = 1.0,
        shutdown_timeout_seconds: float = 2.0,
        exporter: SpanExporter | None = None,
    ) -> None:
        target = _validate_settings(
            endpoint,
            service_name,
            sample_ratio,
            queue_capacity,
            batch_size,
            schedule_delay_seconds,
            export_timeout_seconds,
            shutdown_timeout_seconds,
        )
        selected = (
            exporter
            if exporter is not None
            else _LoopbackOtlpExporter(target, export_timeout_seconds)
        )
        self._exporter = _CountingExporter(selected)
        self._processor = _CountingProcessor(
            self._exporter,
            capacity=queue_capacity,
            batch_size=batch_size,
            delay_ms=int(schedule_delay_seconds * 1000),
            timeout_ms=int(export_timeout_seconds * 1000),
        )
        self._provider = TracerProvider(
            resource=Resource({"service.name": service_name}),
            sampler=ParentBased(root=TraceIdRatioBased(sample_ratio)),
            shutdown_on_exit=False,
            meter_provider=_METERS,
        )
        self._provider.add_span_processor(self._processor)
        self.tracer: Tracer = _OtelTracer(self._provider, self._processor)
        self._shutdown_timeout = shutdown_timeout_seconds
        self._loop: asyncio.AbstractEventLoop | None = None
        self._flush_thread: Thread | None = None
        self._flush_future: asyncio.Future[bool] | None = None
        self._close_future: asyncio.Future[None] | None = None
        self._sealed = False
        self._close_report: ShutdownReport | None = None
        self._stop, self._done = Event(), Event()
        self._export_thread = Thread(
            target=self._finish_export, name="tether-otel-export", daemon=True
        )
        self._export_thread.start()

    @property
    def stats(self) -> TelemetryStats:
        return self._processor.stats()

    async def flush(self, timeout_seconds: float = 2.0) -> bool:
        loop = self._owned_loop()
        timeout = _finite_positive(timeout_seconds, "flush_timeout_invalid")
        future = self._shared_flush(loop)
        if future is None:
            return False
        return bool(await _await_shield(future, timeout))

    async def aclose(self) -> ShutdownReport:
        self._sealed = True
        self._processor.stop_accepting()
        self._stop.set()
        if self._loop is None or not self._loop.is_closed():
            loop = self._owned_loop()
            future = self._close_future
            if future is None:
                self._close_future = future = cast(asyncio.Future[None], loop.create_future())
            if self._done.is_set() and not future.done():
                future.set_result(None)
            limit = self._shutdown_timeout + _OBSERVE_GRACE_SECONDS
            await _await_shield(future, limit)
        return self._report()

    def _report(self) -> ShutdownReport:
        saved, settled = self._close_report, self._done.is_set()
        if settled and saved is not None and (saved.drained or self._processor.worker_alive()):
            return saved
        if settled and not self._processor.worker_alive():
            self._processor.note_closed()
            self._close_report = ShutdownReport(drained=True, outstanding=False, stats=self.stats)
            return self._close_report
        return ShutdownReport(drained=False, outstanding=True, stats=self.stats)

    def _finish_export(self) -> None:
        self._stop.wait()
        flush = self._flush_thread
        if flush is not None:
            flush.join(self._shutdown_timeout)
        self._processor.shutdown_bounded(max(1, int(self._shutdown_timeout * 1000)))
        alive = self._processor.worker_alive() or (flush is not None and flush.is_alive())
        if not alive:
            self._processor.note_closed()
        self._close_report = ShutdownReport(drained=not alive, outstanding=alive, stats=self.stats)
        self._done.set()
        _signal(self._loop, self._close_future, None)

    def _owned_loop(self) -> asyncio.AbstractEventLoop:
        loop = asyncio.get_running_loop()
        if self._loop is None:
            self._loop = loop
        if self._loop is not loop:
            raise RuntimeError("otel_loop_mismatch")
        return loop

    def _shared_flush(self, loop: asyncio.AbstractEventLoop) -> asyncio.Future[bool] | None:
        if self._sealed:
            return None
        current = self._flush_future
        if current is not None and not current.done():
            return current
        future = cast(asyncio.Future[bool], loop.create_future())
        self._flush_future = future
        self._flush_thread = Thread(
            target=_run_flush,
            args=(self._provider, loop, future),
            name="tether-otel-flush",
            daemon=True,
        )
        self._flush_thread.start()
        return future


def create_profile(
    endpoint: str,
    *,
    service_name: str = _SERVICE_NAME,
    sample_ratio: float = 1.0,
    queue_capacity: int = 256,
    batch_size: int = 32,
    schedule_delay_seconds: float = 0.1,
    export_timeout_seconds: float = 1.0,
    shutdown_timeout_seconds: float = 2.0,
) -> LocalOtlpProfile:
    return LocalOtlpProfile(
        endpoint=endpoint,
        service_name=service_name,
        sample_ratio=sample_ratio,
        queue_capacity=queue_capacity,
        batch_size=batch_size,
        schedule_delay_seconds=schedule_delay_seconds,
        export_timeout_seconds=export_timeout_seconds,
        shutdown_timeout_seconds=shutdown_timeout_seconds,
    )


def _validate_settings(
    endpoint: str,
    service_name: str,
    sample_ratio: float,
    queue_capacity: int,
    batch_size: int,
    delay: float,
    export_timeout: float,
    shutdown_timeout: float,
) -> LoopbackEndpoint:
    target = parse_loopback(endpoint)
    if service_name != _SERVICE_NAME:
        raise ValueError("service_name_invalid")
    if not math.isfinite(sample_ratio) or not 0 <= sample_ratio <= 1:
        raise ValueError("sample_ratio_invalid")
    if queue_capacity < 1 or batch_size < 1 or batch_size > queue_capacity:
        raise ValueError("queue_limits_invalid")
    _finite_positive(delay, "schedule_delay_invalid")
    _finite_positive(export_timeout, "export_timeout_invalid")
    _finite_positive(shutdown_timeout, "shutdown_timeout_invalid")
    return target


def _finite_positive(value: float, code: str) -> float:
    if not math.isfinite(value) or value <= 0:
        raise ValueError(code)
    return value


def _projected_attributes(values: Mapping[str, TraceScalar] | None) -> dict[str, TraceScalar]:
    return {
        key: safe
        for key, value in (values or {}).items()
        if (safe := project_attribute(key, value)) is not None
    }


def _export_body(spans: Sequence[ReadableSpan]) -> tuple[bytes, int]:
    rebuilt: list[ReadableSpan] = []
    rejected = 0
    for span in spans:
        clean, count = sanitize_span(span)
        rebuilt.append(clean)
        rejected += count
    return encode_spans(rebuilt).SerializeToString(), rejected


def _run_flush(
    provider: TracerProvider, loop: asyncio.AbstractEventLoop, future: asyncio.Future[bool]
) -> None:
    try:
        result = bool(provider.force_flush())
    except Exception:
        result = False
    _signal(loop, future, result)


async def _await_shield(future: asyncio.Future[Any], limit: float) -> Any:
    try:
        return await asyncio.wait_for(asyncio.shield(future), limit)
    except TimeoutError:
        return False


def _signal(
    loop: asyncio.AbstractEventLoop | None, future: asyncio.Future[Any] | None, result: Any
) -> None:
    if loop is None or future is None:
        return
    try:
        loop.call_soon_threadsafe(lambda: future.set_result(result) if not future.done() else None)
    except RuntimeError:
        return


def _span_ids(span: OtelSpan) -> TraceIds | None:
    context = span.get_span_context()
    if not context.is_valid:
        return None
    return TraceIds(
        trace_id=f"{context.trace_id:032x}",
        span_id=f"{context.span_id:016x}",
        trace_flags=int(context.trace_flags),
    )
