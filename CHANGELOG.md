# Changelog

## Unreleased

- The `otel` extra pins `opentelemetry-api`, `opentelemetry-sdk` and
  `opentelemetry-exporter-otlp-proto-common` to 1.45.2, which fixes GHSA-mf5v-w3w3-f6cg (quadratic-time
  `traceparent` parsing). Tether never calls the affected extractor. A base install without the extra still
  gets `opentelemetry-api` through `pydantic-ai-slim` and can resolve 1.45.1; require 1.45.2 or later in
  your own dependencies to exclude it.
- `SqliteStore` creates its database and missing parent directories private to the owner. Opening an existing database removes group and other access from it and its `-wal`, `-shm` and
  `-journal` files when this user owns them and they are not symlinks. This also applies to a database you
  had deliberately shared with a group. Existing directories are not changed. These changes assume that
  nobody else can write to the directory: most are made by path, so a file swapped in during the open can
  be changed instead. Concurrent first opens can still raise `RootBusy`, as before; retry the open. Under a
  umask that removes owner read or write, concurrent opens from several processes can also fail with a
  read-only or unavailable error.
- The `web_page_load` and `web_search` tools refuse an initial URL, and every redirect, whose host resolves to a
  non-public address (private, loopback, link-local, reserved, multicast, or an IPv4-mapped form of one).
  A host that does not resolve is skipped in search instead of aborting it, a result with an invalid
  anchor is skipped together with its snippet, and a page that declares an unknown charset is decoded as
  UTF-8.
- A model credential is sent only over HTTPS or to the literal hosts `localhost`, `127.0.0.1` and `::1`. CLI discovery, JSON profiles and the
  compatible adapter refuse an authenticated plain-HTTP URL to any other host before a request is made.
- The remote client ignores proxy environment variables, so the bearer token never reaches a proxy, and it
  reads each request's response with a size cap; the events stream keeps its own `max_sse_line_bytes` and `max_sse_event_bytes` caps. `max_response_bytes` (default 4 MiB) refuses a response whose
  `Content-Length` or accumulated body exceeds it.
- Streamed tool calls are ordered by the provider's index, not by the order their first fragments arrived,
  so a provider that interleaves fragments no longer reorders the calls that are accepted and run.
- Recovery in the JSONL and SQLite stores skips a session that still has a retained or live worker instead
  of failing the whole pass; SQLite raises `WorkerOutstanding` only when every candidate was skipped. JSONL
  recovery also clamps a `now` later than the store's clock and refuses a naive datetime.
- The base dependencies require `opentelemetry-api>=1.45.2`. A plain install gets the API through
  `pydantic-ai-slim`, so it could resolve 1.45.1, which has GHSA-mf5v-w3w3-f6cg; the floor excludes it.

## 0.4.2

See the [release notes](docs/releases/0.4.2.md), which also cover upgrading.

- An audit sink may declare `accepts_audit(*, context, kind, detail) -> bool` (`SelectiveAuditSink`). Tether
  asks it when it submits a record, before the record takes one of the `max_pending_events` delivery slots;
  a record it declines is never queued or emitted and counts as `declined` in `audit_stats`, not as lost. A
  sink that would discard many records (for example, the allowed gates of a follower replaying history)
  then no longer fills the queue and causes other records to be dropped as `dropped_full`. A sink without
  the method still receives every record. An answer that raises or is not a `bool` queues the record and
  counts as `selection_failed`. `DeliveryStats` gains the two counters. No default changes. The method runs
  in an empty `contextvars` context; a coroutine answer (an `async def` method) is closed unawaited and
  counts as `selection_failed`. `audit_sink_suite` checks a selective sink and reports `selects`, and
  `tether.testing.telemetry.SelectingAuditSink` is its test double.
- A follower asks `read_session` once for each event of a followed session instead of twice: the feed's
  check and the session's were the same question. An owner-wide feed still asks both.
- The web API's event stream no longer reads events ahead of the writer or takes a session snapshot (two
  more checks and a store read) before every frame. It asks the follower for the next event only when it
  can write it, so the follower's own check is the write-time check: after `read_session` is refused no
  further frame is written, however slowly the client reads, as before. Each frame still rechecks the
  caller's identity; the snapshot runs when a session stream opens, after every `event_batch_limit` frames
  and on each heartbeat, and for an event that arrived during a heartbeat. A replayed event now costs one
  check instead of four on a session stream and two instead of four on an owner-wide stream. A policy or
  audit sink that counted the checks per event sees fewer. `ApiSettings.event_queue_size` no longer sizes
  a buffer; a slow client is bounded by the follower's queue (`Lagged`, then `ResyncRequired`).

## 0.4.1

See the [release notes](docs/releases/0.4.1.md), which also cover upgrading.

- The PostgreSQL store renews a running turn's lease in the transaction that appends its entries, so an
  append takes one transaction instead of two. The lease rules are unchanged.
- The PostgreSQL store checks its tables, revision, identity and durability settings with one statement in
  each transaction instead of three. What it checks, and how often, is unchanged.
- When the engine loads several stored messages of a session together, it asks the policy for `read_session`
  once, before the load, instead of once for each message. The `authorization` entry and its audit record
  carry `message_count`, `first_position` and `last_position`. A policy or audit sink that counted one
  `read_session` for each message now sees one for each load.

## 0.4.0

See the [release notes](docs/releases/0.4.0.md), which also cover upgrading.

- **Breaking:** `ClientHost(...)` and `Client(...)` can no longer be constructed directly and raise
  `TypeError`. Use `ClientHost.open()` or `ClientHost.from_ports()`, then `host.client(actor)`.
- Added a local SQLite session store: `SqliteSettings` in the client and `--sqlite` in the CLI. Several
  processes on one computer can share its sessions. A network file system is not supported.
- Added the optional `otel` extra, `tether.adapters.otel`, which sends content-free spans to an explicit
  loopback OTLP/HTTP collector.
- The `databricks-ai-gateway-stream-v1` stream profile now maps the gateway's cache counts to
  `TokenUsage.cache_read_tokens` and `cache_write_tokens`. A contradictory count refuses the reply.
- Removed the unused nonstreaming path inside the compatible-model adapter. The model port only streams.
- A model's tool call whose arguments string is empty or holds only JSON whitespace (space, tab, CR, LF)
  is now read as `{}` instead of refusing the reply. Malformed, non-object, null and missing arguments are
  still refused, and the tool's schema still applies.
- Closing a host no longer loses queued audit records silently. `aclose()` returns `False` when Tether
  dropped or canceled any, the number is logged, and the new `ClientHost.audit_stats` reports it as
  `undelivered`.
- Added `ClientPorts.telemetry_limits`, so a host with a slow audit sink can raise the one-second
  delivery and drain limits. The defaults are unchanged.
- A tool may offer a read-only `reconcile` check. On an explicit resume, clear evidence settles an
  unknown effect through the same one-winner path as `resolve`. Automatic resume never runs it, a
  not-completed answer does not send the effect again, and inconclusive evidence leaves the barrier.
- Resolving an unknown direct tool command records its closing result outside the model transcript.
- Added opt-in automatic resume: `resume="auto"` with an async `resume_actor` continues the turns that
  this application's recovery closes. It requires `recover_interval`.
- Added `recover_interval`, which repeats recovery while the application is open.
- The session service's PostgreSQL recovery now runs in small passes that skip busy sessions, so a
  busy worker, a large backlog or one corrupt session no longer fails it. Calling `recover` directly is unchanged.
- The terminal session list keeps the highlighted session across refreshes and opens the session chosen with Enter.

## 0.3.2

See the [release notes](docs/releases/0.3.2.md) and the [publication receipt](docs/helix/03-test/evidence/release-032-publication-20261108.md), recorded at source commit `236c569`.

- Added the explicitly selected `databricks-ai-gateway-stream-v1` stream profile for models called through a Databricks AI Gateway. The default profile is unchanged.
- A streamed model reply that Tether refuses now keeps the gateway's request id on `ModelUnavailable.request_id` and `ModelUnavailable.receipt`.

## 0.3.1

See the [release notes](docs/releases/0.3.1.md) and the [publication receipt](docs/helix/03-test/evidence/release-031-publication-20261108.md), recorded at source commit `ee78105`.

- Runtime dependencies are ranges, not exact pins: `pydantic>=2.12,<2.15`, `pydantic-ai-slim>=2.59.0,<2.63` and `anyio>=4.15.1,<5`.
- The reference Bash tool waits for its killed process group to exit before it reports cancellation or completion.
- The reference terminal UI no longer discards text typed while a new session is opening.

## 0.3.0

No release note or publication receipt exists for this release. The tag `v0.3.0` points at commit `5a4c0b5`, whose history adds the web platform and an embeddable client, performance gates, and live-app qualification. The [0.3.1 release notes](docs/releases/0.3.1.md) state that the API is unchanged from 0.3.0.

## 0.2.0

See the [publication receipt](docs/helix/03-test/evidence/release-020-publication-20261106.md) and the [source qualification receipt](docs/helix/03-test/evidence/release-020-source-qualification-20261029.md); there is no release note. The tag `v0.2.0` points at commit `05ba0d9`, which merges the qualified consumer capabilities, in-place streamed replies in the terminal UI, common terminal UI tools with simple model startup, and the microsite source.

## 0.1.0

See the [final qualification receipt](docs/helix/03-test/evidence/p0-qualification-20261028.md#final-010-qualification--2026-10-29); there is no release note. The tag `v0.1.0` points at commit `e0996bd`, the first tagged release of the `novirhiza-tether` distribution.
