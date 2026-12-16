"""A tool call without arguments may arrive as an empty string; nothing else is repaired."""

from __future__ import annotations

import json
from typing import Any

import httpx2 as httpx
import pytest
from pydantic import BaseModel
from test_compatible_adapter import CredentialProbe
from test_gated_execution import DemoTool, Harness

from tether.adapters.openai_compat import OpenAICompatModel
from tether.adapters.pydantic_ai.wire import (
    GATEWAY_STREAM_PROFILE,
    STRICT_STREAM_PROFILE,
    StreamingWireValidator,
    validate_wire,
)
from tether.runtime.pydantic_ai.validation import validate_response
from tether.types import ModelResponse, ModelUnavailable, ToolSpec
from tether.types.execution import Actor

pytestmark = pytest.mark.anyio

TOOL = ToolSpec(name="write", description="Fabricated", input_schema={"type": "object"})
# Python's str.strip() removes these, but JSON does not allow them as whitespace.
OTHER_SPACE = "\u00a0\u000b\u000c\u001c\u001d\u001e\u001f\u0085\u2028\u3000"
WIRES = pytest.mark.parametrize("wire", ["stream", "json"])


@pytest.fixture
def anyio_backend():
    return "asyncio"


def body(function: dict[str, Any] | None, finish: str, wire: str) -> bytes:
    """One fabricated reply: a tool call in one stream delta, or the same call as one JSON body."""
    common = {"id": "fabricated-reply", "created": 1, "model": "fabricated-wire-model"}
    message: dict[str, Any] = {"role": "assistant", "content": None if function else "Done"}
    call = {"id": "fabricated-call", "type": "function", "function": function}
    if wire == "json":
        message |= {"tool_calls": [call]} if function else {}
        choice = {"index": 0, "finish_reason": finish, "message": message}
        return json.dumps(common | {"object": "chat.completion", "choices": [choice]}).encode()
    message |= {"tool_calls": [{"index": 0} | call]} if function else {}
    frames = [
        common
        | {
            "object": "chat.completion.chunk",
            "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
        }
        for delta, reason in ((message, None), ({}, finish))
    ]
    return b"".join(b"data: " + json.dumps(f).encode() + b"\n\n" for f in frames) + (
        b"data: [DONE]\n\n"
    )


def parse(function: dict[str, Any], limits, wire: str, finish: str = "tool_calls") -> ModelResponse:
    data = body(function, finish, wire)
    if wire == "json":
        return validate_wire(data, (TOOL,), limits)
    validator = StreamingWireValidator((TOOL,), limits)
    validator.feed(data)
    return validator.finish()


@WIRES
@pytest.mark.parametrize("raw", ["", " ", "\r\n\t "])
def test_blank_arguments_are_an_empty_object(limits, wire, raw):
    assert parse({"name": "write", "arguments": raw}, limits, wire).tool_calls[0].arguments == {}


@WIRES
@pytest.mark.parametrize(
    "function",
    [{"arguments": raw} for raw in ("{", "}", "{} {}", "null", "[]", '""', "0", '{"a":1,"a":2}')]
    + [{"arguments": None}, {}],
    ids=lambda function: repr(function.get("arguments", "absent")),
)
def test_every_other_malformed_or_missing_value_is_still_refused(limits, wire, function):
    with pytest.raises(ModelUnavailable, match="invalid_response"):
        parse({"name": "write"} | function, limits, wire)


@WIRES
@pytest.mark.parametrize("space", OTHER_SPACE, ids=ascii)
def test_whitespace_outside_json_is_still_refused(limits, wire, space):
    for raw in (space, f" {space}\n"):
        with pytest.raises(ModelUnavailable, match="invalid_response"):
            parse({"name": "write", "arguments": raw}, limits, wire)


@WIRES
def test_a_truncated_call_with_blank_arguments_is_not_executable(limits, wire):
    response = parse({"name": "write", "arguments": ""}, limits, wire, finish="length")
    with pytest.raises(ModelUnavailable, match="invalid_terminal"):
        validate_response(response, (TOOL,), limits)


class NoArguments(BaseModel):
    pass


class NoArgumentTool(DemoTool):
    input_model = NoArguments

    async def run(self, ctx, args):
        self.calls.append(args.model_dump())
        return "Fabricated result"


async def run_turn(limits, tool, wire, profile, *, raw="", finish="tool_calls", stop="final"):
    """Run one turn through the compatible adapter: one tool call, then a final answer."""
    replies = [
        body({"name": "write", "arguments": raw}, finish, wire),
        body(None, "stop", wire),
    ]
    kind = "application/json" if wire == "json" else "text/event-stream"
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, content=replies.pop(0), headers={"content-type": kind})

    h = Harness(limits, tool=tool)
    h.actor = Actor(id="fabricated-owner", credential=CredentialProbe())
    h.engine.model = model = OpenAICompatModel(
        base_url="https://fabricated.invalid/v1",
        tiers={"demo": "fabricated-wire-model"},
        limits=limits,
        output_limit_field="max_tokens",
        transport=httpx.MockTransport(handler),
        stream_profile=profile,
    )
    try:
        assert (await h.run()).stop_reason == stop
    finally:
        await model.aclose()
    return h, requests


PATHS = pytest.mark.parametrize(
    ("wire", "profile"),
    [
        ("stream", STRICT_STREAM_PROFILE),
        ("stream", GATEWAY_STREAM_PROFILE),
        ("json", STRICT_STREAM_PROFILE),
    ],
)


@PATHS
async def test_a_tool_without_parameters_runs(limits, wire, profile):
    tool = NoArgumentTool()
    _, requests = await run_turn(limits, tool, wire, profile)
    assert tool.calls == [{}]
    assert len(requests) == 2
    assert requests[1]["messages"][-2]["tool_calls"][0]["function"]["arguments"] == "{}"


@PATHS
async def test_a_tool_with_required_parameters_still_refuses(limits, wire, profile):
    tool = DemoTool()
    h, _ = await run_turn(limits, tool, wire, profile)
    assert tool.calls == []
    assert h.facts("tool_call")[-1].facts["reason"] == "invalid_arguments"


@PATHS
async def test_a_truncated_call_does_not_run_its_tool(limits, wire, profile):
    tool = NoArgumentTool()
    h, requests = await run_turn(
        limits, tool, wire, profile, finish="length", stop="model_incomplete"
    )
    assert tool.calls == []
    assert h.facts("tool_call") == []
    assert len(requests) == 1


@PATHS
async def test_whitespace_outside_json_does_not_run_a_tool(limits, wire, profile):
    tool = NoArgumentTool()
    h, _ = await run_turn(limits, tool, wire, profile, raw="\u00a0", stop="model_unavailable")
    assert tool.calls == []
    assert h.facts("tool_call") == []
