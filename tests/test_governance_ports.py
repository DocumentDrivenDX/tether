"""CONTRACT-002 section 2 scope binding and spec resolution ports with their core dummies."""

import asyncio

import pytest
from pydantic import ValidationError

from tether import client, ports
from tether.engine.governance import FixedSpec, NoScope, RequestedSpec, SpecRequired
from tether.types.execution import (
    Actor,
    AgentSpec,
    Bound,
    ExecutionDenied,
    NeedsInput,
    ScopeBinder,
    SessionState,
    SpecResolver,
)

ACTOR = Actor(id="owner")
SESSION = SessionState(id="session", owner="owner")


def spec(spec_id: str = "fabricated") -> AgentSpec:
    return AgentSpec(
        id=spec_id,
        version="1",
        title="Fabricated",
        instructions="Answer briefly.",
        model="test",
        ext={"stage": {"steps": ["one"]}},
    )


def test_bound_validates_contract_json_into_string_tuples() -> None:
    bound = Bound.model_validate_json('{"updates": {"region": ["north", "south"]}}')

    assert bound.updates == {"region": ("north", "south")}
    assert Bound().updates == {}


def test_bound_refuses_non_string_update_values() -> None:
    with pytest.raises(ValidationError):
        Bound.model_validate({"updates": {"region": [1]}})
    with pytest.raises(ValidationError):
        Bound.model_validate({"updates": {"region": "north"}})


def test_needs_input_refuses_empty_reply() -> None:
    assert NeedsInput(reply="Which region?").reply == "Which region?"
    with pytest.raises(ValidationError):
        NeedsInput(reply="")


def test_governance_values_are_frozen() -> None:
    bound = Bound(updates={"region": ("north",)})
    needs = NeedsInput(reply="Which region?")
    with pytest.raises(ValidationError):
        bound.updates = {}
    with pytest.raises(ValidationError):
        needs.reply = "Other"


def test_governance_values_forbid_extra_fields() -> None:
    with pytest.raises(ValidationError):
        Bound.model_validate({"updates": {}, "kind": "fixed"})
    with pytest.raises(ValidationError):
        NeedsInput.model_validate({"reply": "Which region?", "code": "scope_required"})


def test_ports_are_exported_where_policy_is() -> None:
    for name in ("Bound", "NeedsInput", "ScopeBinder", "SpecResolver"):
        assert getattr(ports, name) is getattr(client, name)
        assert name in client.__all__


def test_no_scope_binds_nothing_with_a_fresh_value() -> None:
    binder: ScopeBinder = NoScope()

    async def scenario() -> tuple[Bound | NeedsInput, Bound | NeedsInput]:
        return (
            await binder.bind(ACTOR, SESSION, "hello", spec()),
            await binder.bind(ACTOR, SESSION, "hello", spec()),
        )

    first, second = asyncio.run(scenario())
    assert first == Bound()
    assert first is not second
    assert isinstance(first, Bound)
    assert isinstance(second, Bound)
    assert first.updates is not second.updates


def test_fixed_spec_returns_copies_of_its_spec() -> None:
    supplied = spec("pinned")
    resolver: SpecResolver = FixedSpec(supplied)

    async def scenario() -> tuple[AgentSpec | NeedsInput, AgentSpec | NeedsInput]:
        return (
            await resolver.resolve(ACTOR, SESSION, "hello", None),
            await resolver.resolve(ACTOR, SESSION, "hello", spec("other")),
        )

    first, second = asyncio.run(scenario())
    assert first == supplied
    assert second == supplied
    assert isinstance(first, AgentSpec)
    assert isinstance(second, AgentSpec)
    assert first is not supplied
    assert first is not second
    assert first.ext is not supplied.ext
    assert first.ext is not second.ext
    supplied.ext["stage"] = "changed"
    assert first.ext == {"stage": {"steps": ["one"]}}
    first.ext["stage"] = "changed"
    assert second.ext == {"stage": {"steps": ["one"]}}


def test_requested_spec_returns_a_copy_of_the_request() -> None:
    requested = spec("requested")
    resolver: SpecResolver = RequestedSpec()

    resolved = asyncio.run(resolver.resolve(ACTOR, SESSION, "hello", requested))

    assert resolved == requested
    assert isinstance(resolved, AgentSpec)
    assert resolved is not requested
    assert resolved.ext is not requested.ext


def test_requested_spec_refuses_a_missing_request() -> None:
    with pytest.raises(SpecRequired) as raised:
        asyncio.run(RequestedSpec().resolve(ACTOR, SESSION, "hello", None))

    assert isinstance(raised.value, ExecutionDenied)
    assert raised.value.reason == "spec_required"
