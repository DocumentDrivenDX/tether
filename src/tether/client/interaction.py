from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from pydantic import InstanceOf, TypeAdapter, ValidationError

from tether.types.execution import Answer, PendingConfirmation


class Interaction(Protocol):
    async def decide(self, pending: PendingConfirmation) -> Answer: ...


class InteractionError(Exception):
    pass


class ScriptExhausted(InteractionError):
    pass


class ScriptInvalid(InteractionError):
    pass


_ANSWER = TypeAdapter(InstanceOf[Answer])


class AutoApprove:
    async def decide(self, pending: PendingConfirmation) -> Answer:
        return Answer(approved=True)


class AutoDecline:
    async def decide(self, pending: PendingConfirmation) -> Answer:
        return Answer(approved=False)


class ScriptedAnswers:
    def __init__(self, answers: Iterable[Answer]) -> None:
        try:
            self._answers = tuple(_ANSWER.validate_python(item) for item in answers)
        except (ValidationError, TypeError) as error:
            raise ScriptInvalid("scripted_answers_invalid") from error
        self._next = 0

    async def decide(self, pending: PendingConfirmation) -> Answer:
        if self._next >= len(self._answers):
            raise ScriptExhausted("scripted_answers_exhausted")
        answer = self._answers[self._next]
        self._next += 1
        return answer.model_copy(deep=True)
