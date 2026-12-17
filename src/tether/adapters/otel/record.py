"""Rebuild the exported span from closed names, statuses, attributes, and resource fields.

The sets match the engine's observer vocabulary. They live here because this
layer cannot import the engine. Anything outside them is omitted and counted.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.util.instrumentation import InstrumentationScope
from opentelemetry.trace import SpanContext, SpanKind, Status, StatusCode

from tether.types.context import CODES
from tether.types.telemetry import TraceScalar

_SPAN_NAMES = frozenset(
    {
        "tether.turn",
        "tether.model_call",
        "tether.tool_call",
        "tether.retrieval",
        "tether.gate",
        "tether.provider_hook",
        "tether.executor_function",
        "tether.async_body",
        "tether.client.create",
        "tether.client.update",
        "tether.operation",
    }
)
_ACTIONS = frozenset(
    {
        "read_session",
        "read_call_payload",
        "call_model",
        "invoke",
        "call_tool",
        "approve",
        "resume",
        "resolve_effect",
        "transition_spec",
        "retrieve",
        "create_session",
        "update_session",
        "close_session",
        "x.tether.archive_session",
        "x.tether.restore_session",
    }
)
_REASONS = CODES | frozenset(
    {
        "allowed",
        "denied",
        "policy_denied",
        "scope_required",
        "budget_exceeded",
        "policy_unavailable",
        "policy_reason_invalid",
        "invalid_arguments",
        "tool_error",
        "outcome_unknown",
        "withheld",
        "cancelled",
        "interrupted",
        "invalid_response",
        "empty_response",
        "step_limit",
        "model_denied",
        "model_unavailable",
        "length",
        "filtered",
        "unknown",
        "failed",
    }
)
_ENUMS: dict[str, frozenset[str]] = {
    "tether.action": _ACTIONS,
    "tether.purpose": frozenset({"answer", "summary", "correction", "auxiliary"}),
    "tether.reason": _REASONS,
    "tether.origin": frozenset({"waiter", "client"}),
    "tether.method": frozenset(
        {
            "capabilities",
            "prompt_section",
            "hidden_tools",
            "before_request",
            "before_call",
            "after_call",
        }
    ),
    "tether.status": frozenset(
        {"prepared", "started", "ok", "error", "incomplete", "denied", "interrupted", "withheld"}
    ),
    "tether.effect": frozenset({"read_only", "effectful"}),
    "tether.replay": frozenset({"safe", "unsafe"}),
    "tether.finish_reason": frozenset({"stop", "tool_calls", "length", "filtered", "unknown"}),
    "tether.outcome": frozenset({"returned", "cancelled", "raised"}),
}
_UUID_FIELDS = frozenset(
    {
        "tether.model_call_id",
        "tether.session_id",
        "tether.phase_turn_id",
        "tether.source_turn_id",
        "tether.invocation_id",
        "tether.worker_attempt_id",
        "tether.retrieval_attempt_id",
        "tether.hook_attempt_id",
        "tether.attempt_id",
    }
)
_INT_FIELDS = frozenset(
    {
        "tether.input_tokens",
        "tether.output_tokens",
        "tether.cache_read_tokens",
        "tether.cache_write_tokens",
        "tether.reasoning_tokens",
        "tether.source_position",
        "tether.authorization_position",
        "tether.call_position",
        "tether.intent_position",
        "tether.entry_position",
    }
)
_BOOL_FIELDS = frozenset({"tether.usage_complete", "tether.allowed"})
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_SCOPE = InstrumentationScope("tether", "0.4.1")
_SERVICE = "tether"
_FALLBACK_NAME = "tether.operation"
_FALLBACK_STATUS = "failed"


def project_span_name(name: str) -> str:
    if name in _SPAN_NAMES:
        return name
    return _FALLBACK_NAME


def project_attribute(name: str, value: object) -> TraceScalar | None:
    return _attribute(name, value)


def project_status_description(reason: str) -> str:
    if reason in _REASONS:
        return reason
    return _FALLBACK_STATUS


def sanitize_span(span: ReadableSpan) -> tuple[ReadableSpan, int]:
    name, rejected = _name(span.name)
    status, status_rejected = _status(span.status)
    attributes, attribute_rejected = _attributes(span.attributes)
    context, parent, state_rejected = _contexts(span)
    resource, resource_rejected = _resource(span.resource)
    start, start_rejected = _instant(span.start_time)
    end, end_rejected = _instant(span.end_time)
    kind, kind_rejected = _kind(span.kind)
    rejected += status_rejected + attribute_rejected + state_rejected
    rejected += resource_rejected + start_rejected + end_rejected + kind_rejected
    rejected += len(tuple(span.events)) + len(tuple(span.links))
    rejected += _scope_rejected(span.instrumentation_scope)
    rebuilt = ReadableSpan(
        name=name,
        context=context,
        parent=parent,
        resource=resource,
        attributes=attributes,
        events=(),
        links=(),
        kind=kind,
        instrumentation_scope=_SCOPE,
        status=status,
        start_time=start,
        end_time=end,
    )
    return rebuilt, rejected


def _name(name: str) -> tuple[str, int]:
    if name in _SPAN_NAMES:
        return name, 0
    return _FALLBACK_NAME, 1


def _status(status: Status) -> tuple[Status, int]:
    code = status.status_code
    rejected = 0
    if code not in (StatusCode.UNSET, StatusCode.OK, StatusCode.ERROR):
        code = StatusCode.UNSET
        rejected = 1
    description = status.description
    if description is None or description == "":
        return Status(code), rejected
    if description in _REASONS:
        return Status(code, description), rejected
    if code is StatusCode.ERROR:
        return Status(code, _FALLBACK_STATUS), rejected + 1
    return Status(code), rejected + 1


def _attributes(values: Mapping[str, object] | None) -> tuple[dict[str, TraceScalar], int]:
    kept: dict[str, TraceScalar] = {}
    rejected = 0
    for key, value in (values or {}).items():
        safe = _attribute(key, value)
        if safe is None:
            rejected += 1
        else:
            kept[key] = safe
    return kept, rejected


def _attribute(name: str, value: object) -> TraceScalar | None:
    allowed = _ENUMS.get(name)
    if allowed is not None:
        return value if type(value) is str and value in allowed else None
    if name in _UUID_FIELDS:
        return value if type(value) is str and _UUID.fullmatch(value) else None
    if name in _INT_FIELDS:
        return value if type(value) is int and value >= 0 else None
    if name in _BOOL_FIELDS and type(value) is bool:
        return value
    return None


def _contexts(
    span: ReadableSpan,
) -> tuple[SpanContext | None, SpanContext | None, int]:
    rejected = _state_size(span.context) + _state_size(span.parent)
    return _clean_context(span.context), _clean_context(span.parent), rejected


def _state_size(context: SpanContext | None) -> int:
    if context is None:
        return 0
    return len(context.trace_state)


def _clean_context(context: SpanContext | None) -> SpanContext | None:
    if context is None:
        return None
    return SpanContext(
        trace_id=context.trace_id,
        span_id=context.span_id,
        is_remote=context.is_remote,
        trace_flags=context.trace_flags,
    )


def _resource(resource: Resource) -> tuple[Resource, int]:
    rejected = 1 if resource.schema_url else 0
    keep_service = False
    for key, value in resource.attributes.items():
        if key == "service.name" and value == _SERVICE:
            keep_service = True
        else:
            rejected += 1
    attributes: dict[str, str] = {"service.name": _SERVICE} if keep_service else {}
    return Resource(attributes), rejected


def _instant(value: int | None) -> tuple[int | None, int]:
    if value is None or type(value) is int:
        return value, 0
    return None, 1


def _kind(kind: SpanKind) -> tuple[SpanKind, int]:
    if kind is SpanKind.INTERNAL:
        return kind, 0
    return SpanKind.INTERNAL, 1


def _scope_rejected(scope: InstrumentationScope | None) -> int:
    if scope is None:
        return 1
    rejected = 0
    if scope.name != "tether" or scope.version != "0.4.1" or scope.schema_url:
        rejected += 1
    values = scope.attributes
    if values is not None:
        rejected += len(tuple(values))
    return rejected
