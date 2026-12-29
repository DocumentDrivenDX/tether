import contextlib
import inspect

from tether.types.execution import (
    Actor,
    AgentSpec,
    Bound,
    NeedsInput,
    ScopeBinder,
    SessionState,
    SpecResolver,
)

from .types import SuiteReport, require

BINDER_CHECKS = (
    "binder_async",
    "binder_result_type",
    "binder_updates_strings",
    "binder_fresh_result",
    "binder_inputs_unchanged",
)
RESOLVER_CHECKS = (
    "resolver_async",
    "resolver_result_type",
    "resolver_fresh_result",
    "resolver_inputs_unchanged",
    "resolver_fails_closed",
)

_RAISED = object()


def _snapshot(*values: Actor | SessionState | AgentSpec | None) -> list[object]:
    return [None if v is None else v.model_dump(mode="python") for v in values]


async def scope_binder_suite(
    binder: ScopeBinder, *, actor: Actor, session: SessionState, spec: AgentSpec, text: str = "hi"
) -> SuiteReport:
    require(inspect.iscoroutinefunction(binder.bind), "binder_async")
    before = _snapshot(actor, session, spec)
    results: list[object] = [await binder.bind(actor, session, text, spec) for _ in range(2)]
    first, second = results
    for result in results:
        require(isinstance(result, Bound | NeedsInput), "binder_result_type")
        if isinstance(result, Bound):
            updates: dict[str, tuple[object, ...]] = dict(result.updates)
            require(
                all(isinstance(v, str) for values in updates.values() for v in values),
                "binder_updates_strings",
            )
    require(first is not second and first is not spec, "binder_fresh_result")
    if isinstance(first, Bound) and isinstance(second, Bound):
        require(first.updates is not second.updates, "binder_fresh_result")
    require(_snapshot(actor, session, spec) == before, "binder_inputs_unchanged")
    return SuiteReport(
        suite="scope_binder", capabilities={}, checks=BINDER_CHECKS, required_external=()
    )


async def spec_resolver_suite(
    resolver: SpecResolver,
    *,
    actor: Actor,
    session: SessionState,
    requested: AgentSpec,
    text: str = "hi",
) -> SuiteReport:
    require(inspect.iscoroutinefunction(resolver.resolve), "resolver_async")
    before = _snapshot(actor, session, requested)
    results: list[object] = [
        await resolver.resolve(actor, session, text, requested) for _ in range(2)
    ]
    first, second = results
    for result in results:
        require(isinstance(result, AgentSpec | NeedsInput), "resolver_result_type")
    require(
        first is not second and first is not requested and second is not requested,
        "resolver_fresh_result",
    )
    require(_snapshot(actor, session, requested) == before, "resolver_inputs_unchanged")
    absent: object = _RAISED
    with contextlib.suppress(Exception):
        absent = await resolver.resolve(actor, session, text, None)
    require(
        absent is _RAISED or isinstance(absent, AgentSpec | NeedsInput), "resolver_fails_closed"
    )
    return SuiteReport(
        suite="spec_resolver", capabilities={}, checks=RESOLVER_CHECKS, required_external=()
    )
