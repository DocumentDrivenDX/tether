import asyncio
import inspect
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from tether.types.execution import Answer, PendingConfirmation

from .types import SuiteReport, require


@dataclass(frozen=True)
class InteractionFixture:
    interaction: Any
    answers: tuple[bool, ...]
    exhausts: bool


InteractionFactory = Callable[[], AbstractAsyncContextManager[InteractionFixture]]


_NOT_RAISED = object()
_RAISED = object()


def _pending() -> PendingConfirmation:
    return PendingConfirmation(
        session_id="fabricated-session",
        invocation_id="fabricated-invocation",
        args_digest="fabricated-args",
        tool_digest="fabricated-tool",
        spec_digest="fabricated-spec",
        actor_id="fabricated-actor",
        tool="fabricated_tool",
        arguments={"path": "fabricated", "nested": {"values": [1, 2]}},
        requested_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


async def interaction_suite(
    factory: InteractionFactory, *, timeout_seconds: float = 10
) -> SuiteReport:
    if not 0 < timeout_seconds < float("inf"):
        raise ValueError("interaction_suite_timeout_invalid")
    async with asyncio.timeout(timeout_seconds), factory() as fixture:
        driver = fixture.interaction
        require(inspect.iscoroutinefunction(driver.decide), "interaction_decide_async")
        pending = _pending()
        before = pending.model_dump(mode="json")
        for expected in fixture.answers:
            outcome = driver.decide(pending)
            require(inspect.isawaitable(outcome), "interaction_decide_awaitable")
            answer = await outcome
            require(isinstance(answer, Answer), "interaction_answer_type")
            require(answer.approved is expected, "interaction_answer_value")
            require(pending.model_dump(mode="json") == before, "interaction_pending_unchanged")
        require(pending == _pending(), "interaction_pending_equal")
        if fixture.exhausts:
            returned: object = _NOT_RAISED
            try:
                returned = await driver.decide(pending)
            except Exception:
                returned = _RAISED
            require(returned is _RAISED, "interaction_exhausted_fails_closed")
            require(pending.model_dump(mode="json") == before, "interaction_pending_after_refusal")
        return SuiteReport(
            suite="interaction",
            capabilities={"exhausts": fixture.exhausts},
            checks=(
                "interaction_decide_async",
                "interaction_decide_awaitable",
                "interaction_answer_type",
                "interaction_answer_value",
                "interaction_pending_unchanged",
                "interaction_pending_equal",
                *(
                    ("interaction_exhausted_fails_closed", "interaction_pending_after_refusal")
                    if fixture.exhausts
                    else ()
                ),
            ),
            required_external=(),
        )
