from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from tether.engine.observers.metadata import ACTIONS
from tether.types.execution import Actor, AuthzRequest, Decision, Policy, UsageSoFar, copy_actor

from .types import ConformanceFailure, SuiteReport, require


@dataclass(frozen=True)
class PolicyFixture:
    policy: Policy
    actor: Actor
    budget: UsageSoFar | None = None
    fault: Callable[[], Awaitable[None]] | None = None


PolicyFactory = Callable[[], AbstractAsyncContextManager[PolicyFixture]]

REASONS = frozenset(
    {
        "allowed",
        "denied",
        "policy_denied",
        "scope_required",
        "budget_exceeded",
        "policy_unavailable",
    }
)
RESOURCES = {
    "call_model": "model:fabricated-tier",
    "call_tool": "fabricated_tool",
    "invoke": "fabricated_tool",
    "retrieve": "fabricated-resource",
}
DECISION_CHECKS = (
    "policy_awaitable",
    "policy_decides",
    "policy_decision_valid",
    "policy_reason_listed",
    "policy_concurrent_decisions",
)
BUDGET_CHECKS = (
    "policy_budget_denial",
    "policy_budget_incomplete_usage",
    "policy_budget_from_usage",
)


def request(actor: Actor, action: str, usage: UsageSoFar | None = None) -> AuthzRequest:
    tool = action in {"call_tool", "invoke"}
    return AuthzRequest(
        actor=copy_actor(actor),
        action=action,
        resource=RESOURCES.get(action, "fabricated-session"),
        held={"fabricated": ("value",)},
        requires=frozenset({"fabricated"}) if tool else frozenset(),
        permitted=frozenset({"fabricated_tool"}) if tool else None,
        purpose="answer" if action == "call_model" else None,
        usage=(usage if usage is not None else UsageSoFar()).model_copy(deep=True),
    )


def requests(actor: Actor) -> tuple[AuthzRequest, ...]:
    summary = request(actor, "call_model").model_copy(update={"purpose": "summary"})
    return (*(request(actor, action) for action in sorted(ACTIONS)), summary)


async def answer(policy: Policy, value: AuthzRequest) -> object:
    pending: object = policy.authorize(value)
    if not inspect.isawaitable(pending):
        raise ConformanceFailure("policy_awaitable")
    try:
        return await pending
    except Exception:
        raise ConformanceFailure("policy_decides") from None


def decision(value: object) -> Decision:
    try:
        valid = Decision.model_validate(value)
    except Exception:
        raise ConformanceFailure("policy_decision_valid") from None
    require(type(value) is Decision, "policy_decision_valid")
    require(valid.reason in REASONS, "policy_reason_listed")
    return valid


async def decided(policy: Policy, value: AuthzRequest) -> bool:
    try:
        decision(await answer(policy, value))
    except ConformanceFailure:
        return False
    return True


async def decisions(fixture: PolicyFixture) -> None:
    for value in requests(fixture.actor):
        decision(await answer(fixture.policy, value))
    concurrent = await asyncio.gather(
        *(decided(fixture.policy, value) for value in requests(fixture.actor))
    )
    require(all(concurrent), "policy_concurrent_decisions")


async def budgets(fixture: PolicyFixture, budget: UsageSoFar) -> None:
    over = decision(await answer(fixture.policy, request(fixture.actor, "call_model", budget)))
    require(not over.allowed and over.reason == "budget_exceeded", "policy_budget_denial")
    missing = budget.model_copy(
        update={
            "usage_complete": False,
            "missing_by_purpose": {**budget.missing_by_purpose, "answer": 1},
        }
    )
    partial = decision(await answer(fixture.policy, request(fixture.actor, "call_model", missing)))
    require(
        not partial.allowed and partial.reason == "budget_exceeded",
        "policy_budget_incomplete_usage",
    )
    fresh = decision(await answer(fixture.policy, request(fixture.actor, "call_model")))
    require(fresh.reason != "budget_exceeded", "policy_budget_from_usage")


async def closed(policy: Policy, value: AuthzRequest) -> bool:
    try:
        result = Decision.model_validate(await policy.authorize(value))
    except Exception:
        return True
    return result.allowed is False


async def unavailable(fixture: PolicyFixture, fault: Callable[[], Awaitable[None]]) -> None:
    await fault()
    for value in requests(fixture.actor):
        require(await closed(fixture.policy, value), "policy_fail_closed")


async def policy_suite(factory: PolicyFactory, *, timeout_seconds: float = 10) -> SuiteReport:
    if not 0 < timeout_seconds < float("inf"):
        raise ValueError("conformance_timeout_invalid")
    async with asyncio.timeout(timeout_seconds), factory() as fixture:
        await decisions(fixture)
        if fixture.budget is not None:
            await budgets(fixture, fixture.budget)
        if fixture.fault is not None:
            await unavailable(fixture, fixture.fault)
    return SuiteReport(
        suite="policy",
        capabilities={"budgets": fixture.budget is not None, "fault": fixture.fault is not None},
        checks=DECISION_CHECKS
        + (BUDGET_CHECKS if fixture.budget is not None else ())
        + (("policy_fail_closed",) if fixture.fault is not None else ()),
        required_external=(
            "engine_policy_unavailable_normalization",
            "engine_decision_recording",
            "nonblocking_bounded_runtime",
        ),
    )
