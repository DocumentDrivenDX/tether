"""Immutable content addresses stay distinct from the single journal result key."""

import asyncio
from typing import cast

from tether.types import Message
from tether.types.canonical import digest
from tether.types.execution import (
    CallManifest,
    ExecutionDenied,
    GuardInput,
    GuardVerdict,
    NewEntry,
    ResultGuard,
    Tool,
    ToolOutput,
)

from .governance import Governance
from .workers import Workers


def result_content_key(invocation_id: str, message: Message) -> str:
    return "result:" + invocation_id + ":" + digest(message.model_dump(mode="json"))


async def cleared(
    gov: Governance,
    guards: tuple[ResultGuard, ...],
    tool: Tool,
    output: ToolOutput,
    *,
    workers: Workers | None = None,
) -> bool:
    """Whether every guard accepts this output with a valid verdict inside its deadline.

    With ``workers``, the wait ends at the deadline even for a guard that ignores cancellation.
    """
    for guard in guards:
        item = GuardInput(
            tool=tool.name,
            output=output.model_copy(deep=True),
            traits=tool.traits.copy(),
            facts=output.facts.copy(),
        )
        session = gov.log.session.model_copy(deep=True)
        try:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + gov.limits.hook_timeout_seconds
            async with asyncio.timeout_at(deadline) as timer:
                pending = (
                    guard.check(item, session)
                    if workers is None
                    else workers.call(gov.log.session.id, guard.check, item, session)
                )
                reply = cast(object, await pending)
            # The clock catches a guard that blocked past the deadline before the timer could run.
            late = timer.expired() or loop.time() >= deadline
            if late or not isinstance(reply, GuardVerdict):
                return False
            if GuardVerdict.model_validate(reply.model_dump(mode="json")).outcome != "ok":
                return False
        except Exception:
            return False
    return True


async def prepare_result(
    gov: Governance,
    invocation_id: str,
    manifest: CallManifest,
    status: str,
    reason: str | None,
    message: Message | None = None,
) -> tuple[Message, list[NewEntry]]:
    message = message or Message(
        role="tool", content=reason or status, tool_call_id=manifest.call_id, is_error=True
    )
    ref = await gov.history.put(
        actor=gov.actor,
        session_id=gov.log.session.id,
        key=result_content_key(invocation_id, message),
        message=message,
    )
    sources = [
        e
        for e in gov.log.entries
        for m in e.call_manifest
        if digest([gov.log.session.id, e.index, m.position]) == invocation_id and m == manifest
    ]
    if len(sources) != 1:
        raise ExecutionDenied("invocation_source_missing")
    source = sources[0]
    return message, [
        NewEntry(
            kind="tool_result" if source.kind == "tool_command" else "message",
            key="message:result:" + invocation_id,
            turn_id=source.turn_id,
            history_ref=ref,
            facts={
                "role": "tool",
                "tool_call_id": message.tool_call_id,
                "is_error": message.is_error,
            },
        ),
        NewEntry(
            kind="tool_call",
            key="result:" + invocation_id,
            turn_id=source.turn_id,
            history_ref=ref,
            facts={
                "invocation_id": invocation_id,
                "tool": manifest.tool,
                "status": status,
                "reason": reason,
                "effect": manifest.effect,
                "replay": manifest.replay,
            },
        ),
    ]
