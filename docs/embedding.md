<!-- helix:publish audience=developer page=embedding kind=tutorial voice=onboarding budget=1200 reviewed=2026-10-29/root/- -->
<!-- helix:source src/tether/client/_composition/host.py sha256:785e232f6d49934e -->
<!-- helix:source src/tether/client/protocol.py sha256:b2abda7561603dcc -->
<!-- helix:source src/tether/client/testing.py sha256:8fbbed8d4c8ab343 -->
<!-- helix:source pyproject.toml sha256:973d053005dce8a9 -->

# Embed Tether

Tether's public Python entry point is `tether.client`. The host composes model,
storage, policy, tools, limits, and optional ports; your application owns identity
resolution, request handling, and the host lifecycle. The [HTTP adapter](web-api.md)
and [remote terminal](remote-terminal.md) are optional consumers of this same client
protocol.

## Install the core

This guide targets the `0.4.2` release ([release notes](releases/0.4.2.md)). The
Python interface packages require this exact core cohort. Core `0.2.0` exposes an
earlier facade without `ClientHost`. In the checkout, `uv sync --frozen` resolves
the workspace source. The registry install below installs the published 0.4.2 release.

```sh
uv add 'novirhiza-tether==0.4.2'
```

The core package metadata requires Python 3.11 or later. Optional interfaces stay in separate
distributions or extras: `novirhiza-tether[tui]` for the reference terminal UI,
`novirhiza-tether[remote]` for the HTTP client transport, and
`novirhiza-tether[postgres]` for PostgreSQL storage. Add only the surfaces your
application uses.

## Compose an explicit host

Provide all required settings. This fabricated example uses the public testing
profile and process-lifetime storage; it does not make restart-durability claims.
For an application, replace the fabricated model, policy, tools, and storage with
the implementations your application owns.

```python
from tether.client import (
    Actor,
    AgentSpec,
    ClientHost,
    ClientLimits,
    ClientSettings,
    ModelExecutionLimits,
    ModelResponse,
    VolatileSettings,
)
from tether.client.testing import demo_policy, fabricated_model_context, scripted_model


async def run() -> None:
    context = fabricated_model_context()
    settings = ClientSettings(
        model=scripted_model(
            [ModelResponse(content="Fabricated reply", finish_reason="stop")]
        ),
        storage=VolatileSettings(),
        policy=demo_policy(),
        client_limits=ClientLimits(
            max_page_size=100,
            max_call_ids=8,
            max_read_bytes=1_048_576,
            max_lookup_entries=1_000,
            read_timeout_seconds=10,
            heartbeat_interval_seconds=15,
            shutdown_timeout_seconds=5,
            follower_queue_size=32,
            max_followers=8,
            max_active_turns=8,
            max_request_bytes=65_536,
        ),
        model_limits=ModelExecutionLimits(
            max_response_bytes=65_536,
            max_tool_argument_bytes=16_384,
            max_attempts=2,
            request_timeout_seconds=30,
            max_retry_delay_seconds=2,
        ),
        context_config=context["context_config"],
        estimator=context["estimator"],
        specs=(
            AgentSpec(
                id="demo",
                version="1",
                title="Fabricated example",
                instructions="Answer the fabricated request.",
                model="demo",
            ),
        ),
        default_spec="demo",
        resume="off",
    )

    async with await ClientHost.open(settings) as host:
        actor = Actor(id="fabricated-user")
        client = host.client(actor)
        session = await client.create(spec="demo")
        result = await (
            await client.send(session.id, "Say hello", spec="demo")
        ).result()
        print(result.messages[-1].content)
```

### Set the limits for production

The `ModelExecutionLimits` defaults are conservative floors, sized for the
fabricated doubles and tests: `max_response_bytes` 8192,
`max_tool_argument_bytes` 512, `max_attempts` 2, `request_timeout_seconds` 5
and `max_retry_delay_seconds` 0.01. They refuse ordinary production responses
and tool arguments rather than letting an unbounded one through. A production
application is expected to set every `ModelExecutionLimits` field for its model
tiers and tools, and to set `ClientLimits.read_timeout_seconds`,
`heartbeat_interval_seconds`, `shutdown_timeout_seconds`, `max_active_turns`
and `max_request_bytes` for its deployment. The example above shows one such
set; the reference terminal client allows 1 MiB responses. Measure your own
largest responses and tool arguments before choosing values.

The default values are versioned by `MODEL_EXECUTION_DEFAULTS_VERSION` and
`CLIENT_DEFAULTS_VERSION` (both 1 in 0.4.2). A release that changes a default
bumps the matching version and names the change in its release notes; defaults
never change silently.

`ClientHost.open()` returns a ready host and `async with` initiates its bounded
shutdown. `await host.aclose()` returns `False` if physical work remains;
`host.drained` reports whether shutdown has settled. After initiating shutdown,
use `await host.wait_closed()` when your application needs to await actual
resource release. Cancelling that waiter does not cancel retained cleanup.
Keep caller-owned dependencies alive until physical work has settled.

Closing delivers the queued audit records within a bounded wait: one second, or
what remains of `shutdown_timeout_seconds` if that is less. Each delivery is also
canceled after one second. For a slower sink, raise both with
`ClientPorts(telemetry_limits=TelemetryLimits(delivery_timeout_seconds=...,
shutdown_timeout_seconds=...))`, and keep `ClientLimits.shutdown_timeout_seconds`
at least as long. If Tether drops or cancels a queued record, `aclose()`
returns `False` and logs the number as a warning. `wait_closed()` can still return
`True`, and `host.drained` can still become true, because they report resource
release only. A host that requires a durable audit record must check that
`host.audit_stats.undelivered` is zero after `wait_closed()`. Records that your sink
refused are counted in `failed`, and records that never entered the queue in
`dropped_full` and `dropped_bytes`.

The queue holds `max_pending_events` records (256 by default). If your sink discards
some records anyway, for example the allowed `read_session` gates of a follower
that replays history, implement `accepts_audit(*, context, kind, detail) -> bool`
on it (`SelectiveAuditSink`). Tether asks it before queueing, so a record it
declines never takes a slot that another record needs; it is counted in `declined`.
Make it a plain method, not `async def`, and answer from the arguments only, without
blocking; it runs in an empty context, so context variables of the turn are not visible
to it. If it raises or answers anything but a `bool`, the record is queued and counted
in `selection_failed`. `audit_sink_suite` checks a sink that has the method, and
`SelectingAuditSink` in `tether.testing.telemetry` is a test double.

A host owns
only resources it creates from its selected settings. `ProvidedStorage` and ports
passed to `ClientHost.from_ports()` are borrowed; close those in their owning
application. A borrowed host requires `resume="off"`. `VolatileSettings()` also
requires `resume="off"` and loses state when the process exits. Use
`LocalJsonlSettings(root=Path(...))` for the explicit local JSONL profile. Use
`SqliteSettings(root=Path(...))` when several processes on one computer should share
sessions in `root/sessions.sqlite`. History stays in JSONL in that directory. A network
file system is not supported. The default `synchronous=FULL` reports `durability=os`;
`NORMAL` reports `durability=process` and can lose the last commits if the operating
system crashes. Use an
explicit PostgreSQL profile when the application needs shared durable storage;
the `postgres` extra installs its adapter but does not configure a database or
identity policy for you.

## Automatic resume

The default `resume="report"` marks a killed turn interrupted and leaves it for a
person to resume. To resume it without one, supply the identity and a recovery
interval:

```python
async def resume_actor(session_id: str) -> Actor | None:
    return await current_actor_for(session_id)  # None leaves it interrupted

settings = replace(
    settings, resume="auto", resume_actor=resume_actor, recover_interval=seconds
)
```

`current_actor_for` is your authentication layer: return the session owner's
`Actor` with a live credential. Tether stores no identity. The interval is
required, because a restart inside the lease window finds nothing at startup;
choose it for how soon a dead turn should be picked up. The resume uses the same
command, planner, policy checks and unknown-effect barrier as
`client(actor).resume(session_id)`, and runs after `open()` returns. It differs in one
way: it never calls a tool's `reconcile` check. Only an explicit resume does.

Only turns that this application's own recovery closes are resumed. A session
that was already interrupted stays interrupted, including one whose process died
after recovery closed its turn but before the automatic resume started. Resume
those explicitly. A `None` answer is logged as `auto_resume_declined`, and a
raised or refused resume as `auto_resume_refused`, with the session id and a
fixed reason or the exception class; neither is retried. The reference CLI and
terminal UI keep reporting interruptions.

`resume_actor` must not block the event loop and must honor cancellation. An
answer that arrives after the hook timeout or during close is discarded, and a
call that ignores cancellation delays shutdown until it returns.

## Bind identity per request

Resolve the authenticated application user on each request and pass an `Actor` to
`host.client(actor)`. Do not share a client across principals. If the actor carries
a credential, Tether does not store it in settings or session history; your
authentication layer remains responsible for credential refresh and revocation.
Keep model credentials, application infrastructure credentials, and user
credentials in their separate owners.

Advanced integrations use typed public ports from `tether.client` and the
interfaces governed by CONTRACT-001 through CONTRACT-005. Call
`ClientHost.from_ports(settings, ports=...)`; do not construct an engine or import
private stores to customize behavior. Every injected port remains caller-owned.

For process-only tests, `tether.client.testing.fabricated_storage()` supplies an
isolated `ProvidedStorage` fixture. Borrowers must close before leaving the
fixture; it cannot establish restart durability or external database behavior:

```python
from dataclasses import replace

from tether.client import ClientHost
from tether.client.testing import fabricated_storage

async with fabricated_storage() as storage:
    test_settings = replace(settings, storage=storage, resume="off")
    async with await ClientHost.open(test_settings) as host:
        client = host.client(actor)
        # Exercise the application against the public client protocol.
```

## Call from synchronous code

Tether's public I/O is asynchronous and each host belongs to the event loop that
opened it. Tether ships no blocking facade. A synchronous web framework owns
the bridge: run one event loop in a thread for the process, open the host on
that loop, and send every call through the same portal.

```python
from contextlib import asynccontextmanager

from anyio.from_thread import start_blocking_portal

from tether.client import ClientHost


@asynccontextmanager
async def open_host(settings):
    async with await ClientHost.open(settings) as host:
        yield host


portal_cm = start_blocking_portal()
portal = portal_cm.__enter__()  # one loop thread for the process
host_cm = portal.wrap_async_context_manager(open_host(settings))
host = host_cm.__enter__()


def send_sync(actor, session_id, text, request_id):
    async def send():
        client = host.client(actor)
        handle = await client.send(session_id, text, request_id=request_id)
        return await handle.result()

    return portal.call(send)
```

On shutdown, call `host_cm.__exit__(None, None, None)`, then
`portal_cm.__exit__(None, None, None)`. Never call a host from a second event loop; a wrong-loop call
raises.

## Optional terminal UI and remote client

The reference TUI accepts a `ClientProtocol` and borrows it. A launcher that owns
the host or remote transport closes it after the UI exits. For a Python HTTP
client, install `novirhiza-tether[remote]` and use
`tether.client.remote.RemoteClient` with a credential provider that returns the
current credential for each request and reconnect. See [Remote terminal](remote-terminal.md)
for the explicit Databricks CLI profile path.

## Public interfaces and qualification

The stable consumer surface is `tether.client`; optional web packages use the
separate `tether_web_api` and `tether_web_ui` namespaces. See the
[versioned API guide](web-api.md), the [React guide](react.md), and
`docs/helix/02-design/contracts/CONTRACT-006-embeddable-client-and-web-api.md`.
Deployment compatibility, storage behavior, and supported version combinations
must be stated with their selected profiles and evidence. A local fabricated
example does not establish a production profile.
