import asyncio
from contextlib import asynccontextmanager

import pytest
from functional_watchdog import MAX_FUNCTIONAL_WATCHDOG_MS

from tether.client import (
    AutoApprove,
    AutoDecline,
    InteractionError,
    ScriptedAnswers,
    ScriptExhausted,
    ScriptInvalid,
)
from tether.testing.conformance import ConformanceFailure, InteractionFixture, interaction_suite
from tether.types.execution import Answer

WATCHDOG = MAX_FUNCTIONAL_WATCHDOG_MS / 1000.0


def run(driver, answers, exhausts):
    @asynccontextmanager
    async def factory():
        yield InteractionFixture(driver, answers, exhausts)

    return asyncio.run(interaction_suite(factory, timeout_seconds=WATCHDOG))


def test_auto_approve_passes():
    report = run(AutoApprove(), (True, True), False)
    assert report.suite == "interaction"
    assert report.capabilities == {"exhausts": False}


def test_auto_decline_passes():
    run(AutoDecline(), (False, False), False)


def test_scripted_answers_pass_and_fail_closed():
    report = run(
        ScriptedAnswers([Answer(approved=True), Answer(approved=False)]), (True, False), True
    )
    assert "interaction_exhausted_fails_closed" in report.checks


def test_scripted_exhaustion_is_typed():
    from tether.testing.conformance.interaction import _pending as pending

    driver = ScriptedAnswers([])
    with pytest.raises(ScriptExhausted) as caught:
        asyncio.run(driver.decide(pending()))
    assert isinstance(caught.value, InteractionError)


class NonAnswer:
    async def decide(self, pending):
        return True


class Mutator:
    async def decide(self, pending):
        pending.arguments["path"] = "changed"
        return Answer(approved=True)


class ReturnsNoneWhenExhausted:
    async def decide(self, pending):
        return None


class ApprovesWhenExhausted:
    async def decide(self, pending):
        return Answer(approved=True)


class SyncDecide:
    def decide(self, pending):
        return Answer(approved=True)


@pytest.mark.parametrize(
    ("driver", "check"),
    [
        (NonAnswer(), "interaction_answer_type"),
        (Mutator(), "interaction_pending_unchanged"),
        (SyncDecide(), "interaction_decide_async"),
    ],
)
def test_negative_controls_fail(driver, check):
    with pytest.raises(ConformanceFailure) as caught:
        run(driver, (True,), False)
    assert str(caught.value) == check


@pytest.mark.parametrize("driver", [ReturnsNoneWhenExhausted(), ApprovesWhenExhausted()])
def test_exhaustion_must_raise(driver):
    with pytest.raises(ConformanceFailure) as caught:
        run(driver, (), True)
    assert str(caught.value) == "interaction_exhausted_fails_closed"


@pytest.mark.parametrize("script", [[True], [{"approved": True}], [None], 5])
def test_scripted_answers_reject_non_answers(script):
    with pytest.raises(ScriptInvalid) as caught:
        ScriptedAnswers(script)
    assert isinstance(caught.value, InteractionError)
