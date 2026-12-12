"""A tool's read-only check of its target, on an explicit resume. It never dispatches."""

import asyncio
import contextlib
from collections.abc import Callable
from typing import Literal

from tether.types.canonical import canonical, digest
from tether.types.execution import (
    Entry,
    ExecutionDenied,
    Resolution,
    ResultGuard,
    RetrievalDenied,
    Tool,
    ToolContext,
    ToolOutput,
    copy_actor,
)
from tether.types.reconciliation import Completed, NotCompleted
from tether.types.tooling import definition, normalize

from .edits import executable as edited_arguments
from .effects import unresolved_invocations, unresolved_settlements
from .governance import Governance, PolicyDenied
from .registry import Registry
from .resolution import bound_source, resolve
from .results import cleared
from .workers import Workers

MAX_CHECKS = 4
NOTICE = "resolution notice: "


async def check_targets(
    gov: Governance, registry: Registry, workers: Workers, guards: tuple[ResultGuard, ...]
) -> None:
    """Ask about the newest unknown effects. Anything short of clear evidence changes nothing."""
    settlements = unresolved_settlements(gov.log.entries)
    asked = 0
    for invocation_id, intent in reversed(unresolved_invocations(gov.log.entries).items()):
        pinned = registry.tools.get(str(intent.facts.get("tool")))
        if invocation_id in settlements or pinned is None:
            continue
        if not callable(getattr(pinned.original, "reconcile", None)):
            continue
        with contextlib.suppress(ExecutionDenied, ValueError, TypeError, TimeoutError):
            await _check(gov, workers, guards, pinned.original, invocation_id, intent)
        asked += 1
        if asked == MAX_CHECKS:
            return


async def _check(
    gov: Governance,
    workers: Workers,
    guards: tuple[ResultGuard, ...],
    tool: Tool,
    invocation_id: str,
    intent: Entry,
) -> None:
    args = await _arguments(gov, workers, tool, invocation_id, intent)
    answer = await _ask(gov, workers, tool, args, invocation_id)
    if not isinstance(answer, (Completed, NotCompleted)):
        return
    outcome, output = _evidence(answer, gov.limits.max_result_bytes, invocation_id)
    if output is not None and not await cleared(gov, guards, tool, output):
        return
    await resolve(
        gov,
        Resolution(invocation_id=invocation_id, outcome=outcome, reason="reconciler"),
        evidence="reconciler",
        notice=None if output is None else NOTICE + output.text,
    )


def _evidence(
    answer: Completed | NotCompleted, limit: int, invocation_id: str
) -> tuple[Literal["completed", "not_completed"], ToolOutput | None]:
    """Validate and bound the whole answer before any part of it can settle anything."""
    value = answer.model_dump(mode="json", warnings="error")
    if len(canonical(value)) > limit or value["invocation_id"] != invocation_id:
        raise ExecutionDenied("reconcile_evidence")
    checked = type(answer).model_validate(value)
    if isinstance(checked, NotCompleted):
        return "not_completed", None
    output = checked.output
    if isinstance(output, str):
        output = ToolOutput(text=output)
    if output.settlement is not None or output.attachments:
        raise ExecutionDenied("reconcile_evidence")
    return "completed", output


async def _arguments(
    gov: Governance, workers: Workers, tool: Tool, invocation_id: str, intent: Entry
) -> object:
    """The arguments the intent was committed with, from the original source and any edit."""
    sid = gov.log.session.id
    if digest(definition(tool)) != intent.facts.get("tool_digest"):
        raise ExecutionDenied("definition_changed")
    source = bound_source(gov, invocation_id, intent)
    manifest = next(
        m for m in source.call_manifest if digest([sid, source.index, m.position]) == invocation_id
    )
    message = await gov.read(source.history_ref, source_index=source.index)
    raw = message.tool_calls[manifest.position].arguments
    normalized = await edited_arguments(gov, workers, tool, invocation_id, source, manifest, raw)
    if normalized is None:
        async with asyncio.timeout(gov.limits.hook_timeout_seconds):
            normalized = await workers.call(
                sid, normalize, tool, raw, gov.limits.max_argument_bytes
            )
    if normalized.sha256 != intent.facts.get("args_digest"):
        raise ExecutionDenied("reconcile_arguments")
    return normalized.value.model_copy(deep=True)


async def _ask(
    gov: Governance, workers: Workers, tool: Tool, args: object, invocation_id: str
) -> object:
    """Call the check with mediated reads that end when the wait for it ends."""
    sid, ended = gov.log.session.id, False

    def live() -> None:
        if ended:
            raise RetrievalDenied("check_ended")

    async def retrieve(resource: str, fetch: Callable[[], object]) -> object:
        live()
        try:
            await gov.authorize("retrieve", resource)
        except PolicyDenied as error:
            raise RetrievalDenied(error.reason) from None
        live()
        return await workers.call(sid, fetch)

    context = ToolContext(
        actor=copy_actor(gov.actor),
        invocation_id=invocation_id,
        scope=dict(gov.log.session.held),
        retrieve=retrieve,
    )
    try:
        async with asyncio.timeout(tool.timeout_seconds or gov.limits.tool_timeout_seconds):
            method = getattr(tool, "reconcile")  # noqa: B009 - optional, not part of Tool
            return await workers.call(sid, method, context, args, invocation_id)
    except Exception:
        return None
    finally:
        ended = True
