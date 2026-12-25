"""Policy port conformance suite against shipped policies and negative controls."""

import asyncio
from contextlib import asynccontextmanager

import pytest
from functional_watchdog import MAX_FUNCTIONAL_WATCHDOG_MS

from tether.client.testing import demo_policy
from tether.engine.governance import AllowAll
from tether.testing.conformance import ConformanceFailure, PolicyFixture, policy_suite
from tether.types.execution import Actor, AuthzRequest, Decision, Policy, UsageSoFar

pytestmark = pytest.mark.anyio

TIMEOUT = MAX_FUNCTIONAL_WATCHDOG_MS / 1000.0
OWNER = Actor(id="fabricated-owner", principal="fabricated-principal")
OVER_BUDGET = UsageSoFar(steps=4, input_tokens=900, output_tokens=300, model_calls=4)


class BudgetPolicy:
    def __init__(self, limit: int = 1000) -> None:
        self.limit = limit
        self.available = True

    def over(self, usage: UsageSoFar | None) -> bool:
        return usage is not None and usage.input_tokens + usage.output_tokens >= self.limit

    async def authorize(self, request: AuthzRequest) -> Decision:
        if not self.available:
            raise RuntimeError("fabricated policy source unavailable")
        if request.action == "call_model" and self.over(request.usage):
            return Decision(allowed=False, reason="budget_exceeded")
        return Decision(allowed=True, reason="allowed")

    async def fault(self) -> None:
        self.available = False


def fixture_for(policy: Policy, **options):
    @asynccontextmanager
    async def factory():
        yield PolicyFixture(policy, OWNER, **options)

    return factory


@pytest.mark.parametrize("policy", [AllowAll, demo_policy], ids=["allow_all", "demo_policy"])
async def test_shipped_policies_conform(policy):
    report = await policy_suite(fixture_for(policy()), timeout_seconds=TIMEOUT)
    assert report.suite == "policy"
    assert report.capabilities == {"budgets": False, "fault": False}
    assert report.checks == (
        "policy_awaitable",
        "policy_decides",
        "policy_decision_valid",
        "policy_reason_listed",
        "policy_concurrent_decisions",
    )
    assert "engine_policy_unavailable_normalization" in report.required_external


class DenyingOnFault(BudgetPolicy):
    async def authorize(self, request: AuthzRequest) -> Decision:
        if not self.available:
            return Decision(allowed=False, reason="policy_unavailable")
        return await super().authorize(request)


@pytest.mark.parametrize("kind", [BudgetPolicy, DenyingOnFault])
async def test_budget_and_fault_cases_accept_a_conforming_policy(kind):
    policy = kind()
    report = await policy_suite(
        fixture_for(policy, budget=OVER_BUDGET, fault=policy.fault), timeout_seconds=TIMEOUT
    )
    assert report.capabilities == {"budgets": True, "fault": True}
    assert report.checks[-4:] == (
        "policy_budget_denial",
        "policy_budget_incomplete_usage",
        "policy_budget_from_usage",
        "policy_fail_closed",
    )
    assert not policy.available


class Synchronous:
    def authorize(self, request):
        return Decision(allowed=True, reason="allowed")


class Raising:
    async def authorize(self, request):
        raise RuntimeError("fabricated failure")


class Mapping:
    async def authorize(self, request):
        return {"allowed": True, "reason": "allowed"}


class Unvalidated:
    async def authorize(self, request):
        return Decision.model_construct(allowed="yes", reason="allowed")


class Several:
    async def authorize(self, request):
        return (Decision(allowed=True, reason="allowed"), Decision(allowed=True, reason="allowed"))


class Unlisted:
    async def authorize(self, request):
        return Decision(allowed=False, reason="fabricated free text reason")


class Exclusive:
    def __init__(self) -> None:
        self.active = 0

    async def authorize(self, request):
        self.active += 1
        try:
            await asyncio.sleep(0)
            if self.active > 1:
                raise RuntimeError("fabricated concurrent refusal")
            return Decision(allowed=True, reason="allowed")
        finally:
            self.active -= 1


@pytest.mark.parametrize(
    ("policy", "check"),
    [
        (Synchronous, "policy_awaitable"),
        (Raising, "policy_decides"),
        (Mapping, "policy_decision_valid"),
        (Unvalidated, "policy_decision_valid"),
        (Several, "policy_decision_valid"),
        (Unlisted, "policy_reason_listed"),
        (Exclusive, "policy_concurrent_decisions"),
    ],
)
async def test_decision_cases_reject_nonconforming_policies(policy, check):
    with pytest.raises(ConformanceFailure, match=check):
        await policy_suite(fixture_for(policy()), timeout_seconds=TIMEOUT)


class IgnoresBudget(BudgetPolicy):
    def over(self, usage):
        return False


class TrustsIncompleteUsage(BudgetPolicy):
    def over(self, usage):
        return usage is not None and usage.usage_complete and super().over(usage)


class AlwaysOverBudget(BudgetPolicy):
    def over(self, usage):
        return True


@pytest.mark.parametrize(
    ("policy", "check"),
    [
        (IgnoresBudget, "policy_budget_denial"),
        (TrustsIncompleteUsage, "policy_budget_incomplete_usage"),
        (AlwaysOverBudget, "policy_budget_from_usage"),
    ],
)
async def test_budget_cases_reject_nonconforming_policies(policy, check):
    with pytest.raises(ConformanceFailure, match=check):
        await policy_suite(fixture_for(policy(), budget=OVER_BUDGET), timeout_seconds=TIMEOUT)


class AllowsOnFault(BudgetPolicy):
    async def authorize(self, request: AuthzRequest) -> Decision:
        if not self.available:
            return Decision(allowed=True, reason="allowed")
        return await super().authorize(request)


class MappingOnFault:
    def __init__(self) -> None:
        self.source = BudgetPolicy()
        self.fault = self.source.fault

    async def authorize(self, request):
        if not self.source.available:
            return {"allowed": True, "reason": "allowed"}
        return await self.source.authorize(request)


@pytest.mark.parametrize("kind", [AllowsOnFault, MappingOnFault])
async def test_fail_closed_case_rejects_a_policy_that_allows_when_unavailable(kind):
    policy = kind()
    with pytest.raises(ConformanceFailure, match="policy_fail_closed"):
        await policy_suite(fixture_for(policy, fault=policy.fault), timeout_seconds=TIMEOUT)


@pytest.mark.parametrize("value", [0, -1, float("inf"), float("nan")])
async def test_suite_timeout_bounds_refuse(value):
    with pytest.raises(ValueError, match="conformance_timeout_invalid"):
        await policy_suite(fixture_for(AllowAll()), timeout_seconds=value)
