---
ddx:
  id: architecture
  type: architecture
  activity: design
  status: draft
  owner: Erik LaBianca
  updated: 2026-12-25
  authoring:
    home: repo
  links:
    - id: product-vision
      kind: informed_by
    - id: prd
      kind: informed_by
    - id: concerns
      kind: informed_by
    - id: ADR-001
      kind: informed_by
    - id: ADR-002
      kind: informed_by
    - id: ADR-003
      kind: informed_by
    - id: ADR-004
      kind: informed_by
    - id: ADR-005
      kind: informed_by
    - id: SPIKE-001
      kind: informed_by
    - id: SPIKE-002
      kind: informed_by
    - id: ADR-012
      kind: informed_by
    - id: ADR-013
      kind: informed_by
    - id: ADR-014
      kind: informed_by
    - id: ADR-015
      kind: informed_by
    - id: ADR-016
      kind: informed_by
    - id: ADR-017
      kind: informed_by
    - id: ADR-018
      kind: informed_by
    - id: ADR-019
      kind: informed_by
    - id: ADR-020
      kind: informed_by
    - id: ADR-021
      kind: informed_by
    - id: CONTRACT-004
      kind: informed_by
    - id: CONTRACT-005
      kind: informed_by
    - id: TP-001
      kind: informs
    - id: SPIKE-003
      kind: informed_by
    - id: SPIKE-004
      kind: informed_by
    - id: ADR-022
      kind: informed_by
    - id: SD-002
      kind: informs
    - id: SD-003
      kind: informs
---

# Architecture

## Scope

Tether is an embedded asynchronous Python library built on Pydantic AI Agent (ADR-003). Agent supplies iteration and typed execution; Tether supplies the invariant facade, application policy, journal/history integration, recovery, session service and owner-scoped Client API. The CLI/TUI and optional HTTP API/browser UI are replaceable consumers of the public client boundary (FR-65/NFR-9). The application owns transport hosting, identity and business state. No second general-purpose loop or AgentKit supervisor is planned.

The PRD and CONTRACT-001 through CONTRACT-005 define required behavior. SPIKE-003/004 provide bounded integration evidence, not blanket production support. SD-001 sequences delivery and qualification; TP-001 assigns proving layers.

## Level 1: System Context

| Element | Type | Purpose | Protocol |
|---|---|---|---|
| Application developer | User | Embeds Tether, provides tools/policy and configuration | Python import |
| End user | User | Drives the application's interface | Application-defined |
| Application / CLI / TUI | External or reference client | Owns identity and presentation; calls Client | In-process async API |
| Model servers | External | Local/self-hosted compatible subset or selected native provider | Qualified HTTP profile via model adapter |
| Execution journal | External | Accepted order, control facts, leases, projections and feed | Live-store port, CONTRACT-003 |
| Authoritative history | External | Original content and observed model exchanges | HistoryProvider, CONTRACT-005 |
| Archive | Optional external | Reference-complete retention/restore or explicitly partial legacy import | Archive ports |
| Telemetry backend | Optional external | Receives metadata-only spans and audit | OTel adapter |

```mermaid
graph TB
    App[Application or reference client] -->|Client API| T[Tether with Agent runner]
    T -->|governed model port| M[Selected model server]
    T -->|control facts and leases| J[Execution journal]
    T -->|authorized source refs| H[HistoryProvider]
    T -.-> A[Optional archive]
    T -.-> O[Optional telemetry backend]
```

## Level 2: Container Diagram

Core runs in the embedding Python process. Optional API, static UI hosting and Databricks integration are separate distributions in the same repository (ADR-022). A reference carrier composes them in one ASGI host; browser assets need no Node runtime. External stores/servers remain replaceable; Agent is an internal runtime dependency.

| Container | Technology | Responsibilities | Communication |
|---|---|---|---|
| Public core and session service | Pydantic, async Python/AnyIO | Public types/ports, invariant facade, session ownership, journal/history mediation, recovery and Client | Tether-owned async interfaces |
| Internal Agent integration | pydantic-ai-slim without provider extras | Agent execution, typed tools/output, deferral/correction, message/Conversation conversion and fixed trusted capabilities | Internal callbacks and ModelPort mediation |
| Model adapter integrations | Pydantic AI native/compatible models; selected provider extras | Provider mapping, strict model outcome/limits, current identity and every physical attempt; shared SDK conversion ownership | Qualified model server API |
| Databricks profile (optional) | Compatible integration and databricks-sdk in its extra | Explicit route/identity/tag configuration and caller-authorized GatewayHistory plus supplement | Qualified Gateway/API/table profile |
| Local JSONL execution/history | Standard library with async offload | Separate accepted journal batches and immutable content; local reference default | CONTRACT-003/005 |
| Postgres / embedded Postgres | Selected psycopg / pgserver extras | Multiprocess live journal, leases, notifications and optional embedded server | Postgres |
| SQLite (optional) | Standard-library sqlite3 with offload | Consumer-selected live store for several processes sharing one file on this computer. A network file system is not supported | Local file |
| Telemetry integration (optional) | OTel SDK extra | Metadata-only tracer/audit and explicit exporter | OTLP as configured |
| Reference CLI / TUI | Standard library / Textual; composition settings | Offline durable JSONL demo and Client commands | Client API |

```mermaid
graph TD
    Client[Client] --> Sessions[Session service]
    Sessions --> Engine[Tether invariant facade]
    Sessions --> Journal[Journal and projections]
    Engine --> Runtime[Internal Agent integration]
    Runtime --> Agent[Pydantic AI Agent]
    Agent --> Bridge[Governed model and tool callbacks]
    Bridge --> Policy[Policy and approval gates]
    Bridge --> Journal
    Bridge --> History[Authoritative HistoryProvider]
    Bridge --> Model[Selected ModelPort adapter]
    Model --> Server[Compatible or native server]
```

## Module Boundaries

**Source Applicability**: source; handwritten Python and TypeScript require enforced public dependency boundaries. The current checker covers existing core ownership; IP-002 extends it with interface/package negative controls before dependent acceptance.

| Module | Responsibility / Owned Types | Public API | Allowed Dependencies | Forbidden Dependencies |
|---|---|---|---|---|
| tether.types / tether.ports | Provider-neutral payloads and external-system protocols | CONTRACT-001 through CONTRACT-005 types/ports | Pydantic, typing, standard library | Agent/SDK objects and optional integrations |
| tether.models | ModelPort stream framing, completion and canonical request snapshots | complete and model helpers (CONTRACT-001) | types, ports, Pydantic, standard library | Agent/SDK objects, native providers, stores, environment |
| tether.models.testing | Model doubles, fabricated cassette codecs and volatile attempt recorder | ScriptedModel, RecordingModel, ReplayModel, ListAttemptRecorder (CONTRACT-001/005) | models, types, ports, Pydantic, standard library/AnyIO | Native SDKs, required credentials, production durability claims |
| tether.engine | Tether invariant facade; spec/policy/guard order, context and commit callbacks, stable invocation/approval rules | Engine, tool declarations and Tether providers | types, ports, context, internal runtime integration, AnyIO | Provider SDKs, store/client implementations, environment, another graph/loop |
| tether.runtime.pydantic_ai | Owns Agent, generic Model bridge, SDK tool/message/Conversation codecs and fixed capability composition | Internal integration only | types, ports, internal Tether callback contracts, pydantic-ai-slim, AnyIO | Engine/session implementations, native provider SDKs, stores, environment, SDK types in public Tether APIs, private graph imports |
| tether.context | Source-addressed strategy/estimator helpers and deterministic dummies | CONTRACT-004 strategies/estimators | types, ports, standard library, AnyIO | Independent model/store clients or another transcript authority |
| tether.sessions | Tether task ownership, lease/recovery orchestration, change bus and summary projections | Tether | types, ports, engine, AnyIO | Native provider SDKs, UI clients, environment |
| tether.client | Public client protocol/types, configuration, construction/lifetime and authorized operations | CONTRACT-006 host/client facade; CONTRACT-003 semantics | types, sessions and private composition helpers | Interface packages and framework/provider types in public exports |
| tether.history | Source refs, history mediation, JSONL content, readiness/correlation helpers | HistoryProvider types and JsonlHistory | types, ports, standard library, AnyIO | Agent execution, provider SDKs, environment |
| tether.adapters.pydantic_ai | Native/compatible model implementations; provider settings, wire/errors/receipts and attempt mediation | ModelPort implementations with Tether-facing payloads | types, ports, canonical model helpers, shared runtime codecs, Pydantic AI model/provider APIs; explicitly selected optional provider SDK closure and local tiktoken vocabulary counting | Engine/session implementations, SDK types in public core payloads, implicit SDK retries or identity fallback |
| tether.adapters.openai_compat | Compatible-server configuration/profile over the selected model integration | OpenAICompatModel/profile as specified by the adapter design | types, ports, adapters.pydantic_ai | A second default HTTPX/SSE protocol implementation, hosted-only behavior |
| tether.adapters.databricks | Gateway configuration and authorized external-history reader; owns databricks.sdk imports | Gateway profile/history integration | types, ports, history, selected model/profile adapters, its extra | Engine/session internals, default-install platform dependency |
| tether.stores.jsonl | Single-writer execution journal, atomic batches, index rebuild and local fencing | JsonlSessionStore | types, ports, stores.projections, standard library, AnyIO | Agent/provider SDKs, environment |
| tether.stores.postgres / embedded | Live-store transaction/lease/feed and optional server lifecycle; own psycopg/pgserver imports | PostgresSessionStore and explicit embedded configuration | types, ports, selected extras | Agent/provider SDKs, engine internals |
| tether.stores.sqlite | Optional live-store implementation | SqliteStore | types, ports, stores.projections, stores.queries, sqlite3 and offload | Agent/provider SDKs, engine internals |
| tether.adapters.otel | Tracer/audit adapter; owns OTel imports | OtelTracer/OtelAuditSink | types, ports, selected extra | Content capture by default, engine implementation |
| tether.scope / tether.guards | Optional scope kinds, bound-context and heuristic guards | Declared guards/kinds | types, ports | Agent internals or a dispatch bypass |
| tether.testing | Public-port doubles/suites/cassettes and qualified runtime test helpers | Contract test kit | Core modules including context helpers and the named runtime integration; test dependencies | Required native provider extras/network credentials |
| tether.cli / tether.tui | Reference terminal consumers and standalone launcher | Client-injected factory and console scripts | tether.client, own presentation/configuration, optional Textual | Engine/Agent/session/store/adapter internals and web packages |

**Integration Owners**: the internal runtime module owns Agent/capability/SDK message and Conversation conversion. Model adapters own provider-specific clients, wire parsing, settings and errors, using those shared codecs; do not build two conversion authorities. The compatible profile configures that adapter rather than reimplementing the protocol. Databricks owns platform authentication/history reads; stores own persistence drivers; OTel and Textual remain in their named integrations.

**Construction Policy**: the application/reference client is the composition root. Explicit settings select model tier/profile, identity mode, stores, limits, capabilities and optional adapters. Engine binds the internal Agent integration to Tether-owned callbacks; external systems enter through ports. SDK configuration and provider clients are constructed at the integration boundary; core code performs no environment discovery. Raw application SDK capabilities cannot be injected to bypass Tether gates.

**Boundary Check**: create scripts/check_layers.py in SD-001 slice 0. Allow production Pydantic AI imports only in the named runtime/model integration owners; integration tests may use public SDK APIs to prove those boundaries, while private graph imports remain forbidden; allow foundation-model SDKs only in installed optional model adapter closures. Reject vendor types in public core APIs, private graph imports, cycles and alternate-loop/default owned-client modules. Each rule needs a planted negative control. Clean base installation includes pydantic-ai-slim but excludes foundation-model SDKs; the offline scripted/custom model and core suites must work. Each installed extra receives its own closure/version tests. SDK use is not treated as hosted lock-in.

### Encapsulated interface components

The public embedding boundary is `tether.client`. It must expose the supported
client protocol, request/result/event/error types and construction/lifecycle
facade. Embedders and interface consumers must not need runtime or storage
implementation imports for ordinary construction, operation or shutdown.
Advanced integrations implement published ports exposed through this boundary.
Exact exports and signatures belong in CONTRACT-003; names are not fixed here.

The following module map details optional interface ownership under ADR-022.
It does not claim that the existing TUI or construction API already conforms.

| Module | Responsibility / Owned Types | Public API | Allowed Dependencies | Forbidden Dependencies |
|---|---|---|---|---|
| tether.client | Stable consumer protocol, exported domain types and host lifecycle facade | Typed client and construction/lifecycle contracts in CONTRACT-003 | Internal session service and private composition helpers; exported core ports/types | TUI, web modules, framework types in public client APIs |
| tether.tui / tether.cli | Terminal presentation and command composition | Entrypoints and client-injected application factory | tether.client, own presentation helpers, optional Textual | Engine, sessions, stores, model adapters; web modules |
| tether_web_api | HTTP translation, versioned wire types and streaming | Client-provider-injected application/router factory | tether.client, own transport helpers and selected optional server framework | Runtime/storage internals, TUI and browser UI modules |
| tether_web_ui | UI hosting/configuration and bundled browser assets | Mountable UI factory and typed presentation configuration | Own assets, selected optional hosting framework; public API wire contract for browser requests | Engine, sessions, stores; Python API implementation internals |
| tether_databricks | Platform identity/settings/resources and host composition | CONTRACT-007 typed carrier factory | tether.client, public tether_web_api/tether_web_ui factories, optional SDK and ASGI runner | Private runtime/storage imports, business tools and UI implementation imports |
| @novirhiza/tether-client | Browser protocol and feed client | CONTRACT-006 TS client exports | Generated versioned schemas and browser primitives | React, UI packages, Python runtime internals |
| @novirhiza/tether-react | Injected provider, hooks and query-cache reconciliation | Typed hooks/provider | Public @novirhiza/tether-client, React, TanStack Query | UI components and deep private client imports |
| @novirhiza/tether-ui | Session components, renderers and opt-in style tokens | Typed components and replacement slots | Public hooks/client types, React | Carrier, reference-app routing, direct network/auth setup |
| apps/reference-web | Default routing/layout and composition | Built SPA | Public browser packages and selected router/build tooling | Python/private npm imports and another session authority |

**Construction and lifetime**: the embedder owns the client host and passes a
client or typed client provider to each interface factory. HTTP authentication
resolves a fresh actor-bound client per request or authorized stream lifetime;
identity must remain current under the client contract. Interface factories do
not create hidden runtimes, stores or global client singletons. Closing a
borrowed client consumer does not close the embedder's host. Standalone launchers
explicitly own and close their host through the public client facade.

**Extension contract**: prefer composition and small typed protocols. Inject
client providers, authentication integration, transport configuration and UI
presentation components through explicit factories. Publish only seams with a
concrete extension use case; avoid a general plugin registry. Subclassing private
controllers, monkey-patching and mutable runtime access are unsupported.
Extensions customize presentation and transport, while the client retains all
policy, approval, dispatch, recovery and disclosure authority.

**Types and compatibility**: core values and errors remain transport-neutral.
The HTTP adapter owns validated wire schemas, versioning and explicit conversion;
framework requests/responses do not leak into the client protocol. Browser code
consumes that wire contract. Defaults, configuration precedence, cancellation,
errors and dependency ownership must be documented for each public factory.
Local and future remote clients must satisfy the same consumer-facing semantics;
remote execution support needs separate qualification.

**Shared sessions**: terminal and browser consumers of the same service and
authorized owner namespace see the same committed sessions. A second interface
does not become another state authority. Prefer one host for simultaneous local
web/TUI operation; independent processes must use a qualified shared-store
profile. Separate local stores do not synchronize automatically. Disconnecting a
consumer does not cancel accepted execution. Approval races, gaps, provisional
text resets and unavailable history preserve CONTRACT-003 behavior.

**Verification**: extend `uv run python scripts/check_layers.py` and its real
negative controls to enforce this map before dependent interface implementation.
Run each Python consumer against a conforming dummy client, type-check embedder
and replacement examples, and prove core imports/installation without UI/server
extras. Exercise replacement API/UI factories and a browser/TUI shared-session
journey under current authorization, reconnect and competing approvals.
These are acceptance obligations; this design change supplies no new runtime
qualification. ADR-022 selects the reference stack and package split. CONTRACT-006/007 own
factory/wire details; SD-002/003 apply them. TP-002/STP-001 and IP-002 bind
qualification and ordered tasks. Exact dependency pins, registry names and
platform behavior remain bounded qualification tasks before dependent acceptance.

### Repository and deployment composition

One repository owns src/tether, packages/web-api, packages/web-ui,
packages/databricks, packages/client-ts, packages/react, packages/ui,
apps/reference-web and examples/databricks-app. Real embedders keep business
code and deployment bindings in their own repositories. Installed-artifact
fixtures outside the checkout prove the same public boundaries.

The optional API uses FastAPI and explicit Pydantic wire models. The reference
UI is a personalized client-rendered React/TypeScript/Vite application with
no SEO/server-rendering requirement. npm workspaces and a root package-lock
produce assets packaged in the UI wheel. React hooks own one query cache;
provisional reply overlays are transient. The carrier mounts API and assets
under one origin, with a configurable prefix and JSON API errors that never
fall through to the SPA. ASGI lifespan forwarding must be explicitly proved.

The Databricks carrier alone reads platform environment/settings, maps trusted
current identity and resource bindings, owns its host, and configures a candidate
H2C-compatible ASGI runner. Apps proxy behavior, remote TUI OAuth access,
credential refresh, 15-second shutdown and external Lakebase durability are
separate live-profile gates. Neither local mocks nor PostgreSQL 18 evidence
qualifies a deployed Apps/Lakebase profile.

## Deployment

The library is embedded in a consumer process. Independent sessions may run concurrently, but one turn holds the session lease and initial tool batches are sequential. The application owns server/browser deployment; no extra Agent service is added. JSONL is the local reference journal/history default; explicit in-memory profiles are volatile. Postgres is the multiprocess profile; optional embedded server and SQLite are separately qualified.

Recovery is capability-qualified. A snapshot does not make external effects atomic. Current identity, durable facts, readable original arguments, original digests and the unresolved-effect barrier govern continuation. Agent history is rebuilt or loaded only from verified journal-bound derivative state.

## Data Flow

This contract trace shows a proposed production boundary, not a live-provider execution claim. The proving baseline is SPIKE-004; full production qualification is in SD-001.

```mermaid
sequenceDiagram
    participant C as Client
    participant T as Session service / invariant facade
    participant A as Agent integration
    participant H as HistoryProvider
    participant J as Execution journal
    participant M as Governed model adapter
    C->>T: send with present actor
    T->>H: authorize READ_SESSION; persist accepted input
    T->>J: lease + input ref + turn start
    T->>A: run with verified source projection and callbacks
    A->>T: prepare context / model callback
    T->>H: authorized bounded source reads
    T->>J: commit context provenance
    T->>M: bounded request + identity + attempt recorder
    M->>J: reserve/render; authorize and commit each physical attempt
    M-->>A: provisional deltas then validated terminal response
    A->>H: persist/bind observed source response
    A->>J: commit reply reference and call manifest before tools
    A->>T: raw-source check; normalize; provider/approval gates
    T->>J: pending normalized binding and verified SDK checkpoint
    T-->>C: confirmation required
    C->>T: confirm with present actor
    T->>H: authorize pending/source reads
    T->>J: record winning approval under lease
    T->>A: resume verified derivative state
    A->>T: re-enter barrier and current gates
    T->>J: accepted intent before dispatch
    T->>T: execute tool; normalize/guard result
    T->>H: persist result content
    T->>J: atomically accept result fact/ref + projections/feed
    T-->>A: return accepted result
    A->>T: next governed model step
    T->>J: accept final answer and turn end
```

A failed/unknown intent or attempt commit prevents dispatch/egress. A possibly executed effect without an accepted result remains unknown. A replay-safe same-id recovery still checks its original bindings and fresh gates; every new effectful invocation remains blocked until resolution. Provisional text is attempt-scoped, never committed success. Model strict-terminal checks also cover structured-output paths that bypass ordinary function-tool hooks.

## History, Context and Recovery Boundaries

Journal facts own execution; HistoryProvider owns original messages/exchanges; Agent messages/Conversation and model context are derived. Accepted SDK checkpoints are versioned and bound to journal heads/source digests. Incoming proposals and tool results must correspond to authorized original/result records; a cache cannot supply invented success or substituted arguments. Unknown codecs fail explicitly.

Context uses CONTRACT-004 full request estimation, source coverage, protected groups and committed provenance. Source and pending reads require current READ_SESSION authorization. Summary requests use the governed model path with purpose, identity, usage and finite budgets; a Harness summarizer cannot add an autonomous nested request path. Reuse grouping/window/summary algorithms only behind this boundary. Harness StepPersistence is not another selected recovery ledger.

The facade maintains the session-wide unknown-effect barrier, authorized manual resolution, actual synchronous-worker lifetime and current authorization. The session service owns recovery orchestration, summary/feed atomicity and reconnect snapshots. SDK events are inputs to those mechanisms, not proof of a committed step.

## Quality Attributes

| Attribute | Target / strategy | Verification |
|---|---|---|
| Reliability | Accepted journal facts once; intent before effect; explicit unknowns; fenced writes; no exactly-once external-effect claim | Durable provider suites, log-prefix properties and real process/storage fault tests |
| Security | Current policy/identity/read gates, immutable approval bindings, fixed capability composition, metadata-only operational output | Authorization/source/cache/terminal regressions plus production negative controls |
| Concurrency | Async I/O, sequential tools, bounded actual-worker permits and slow-subscriber queues | Cancellation, worker/barrier and feed-concurrency suites |
| Provider independence | Provider-neutral base; compatible local subset and optional native profiles | Clean dependency closures and per-profile live/mock model-port suites |
| Testability | Public ports with doubles, deterministic fabricated replay, selected Agent boundary tests | Port/runtime suites and cassette drift checks |
| Time to try | Offline scripted Model and durable local JSONL reference clients | Timed warm/cold quickstart with no credentials/network |
| Performance | PRD NFR-7 proposed budgets qualified at the reference workload | Benchmarks establish/protect budgets; spike durations are not benchmarks |
| Portability | Python 3.11 floor and explicitly qualified Linux/macOS/interpreter/dependency matrix | Release CI matrix and installed-package tests |

## Decisions and Tradeoffs

| Decision | Status | Rationale | Follow-up |
|---|---|---|---|
| ADR-002: Pydantic AI model integration reuse | Accepted | Reuse provider/stream/usage mapping; strict Tether boundary | Q1/Q2/Q9 in SD-001 |
| ADR-003: Agent is the selected internal runner | Accepted | Public integration seams work; no demonstrated need for another loop | Production qualification, not another runner selection exercise |
| ADR-012: Optional provider SDK isolation | Accepted | Base/custom-model path needs no hosted account | Q0 closure and boundary controls |
| ADR-001/014/015: Async workers, effects and approval invariants | Proposed; governing behavior | Current identity, intent/unknowns and exact normalized bindings | Q1/Q4/Q5 |
| ADR-004/005/010/018/019: Client, journal/history, storage and recovery | Proposed; governing behavior | One control authority with qualified storage and source readiness | Q3/Q4/Q6 |
| ADR-020: Local JSONL reference default; Postgres for multiprocess storage | Proposed; governing behavior | JSONL history and journal are the local default, in-memory serves tests and volatile demos, Postgres serves multiprocess applications, SQLite is optional | Q3/Q4/Q6 |
| ADR-021: Bounded source-addressed context | Proposed; governing behavior | Immutable originals and governed summaries | Q3 |
| ADR-011: Identity is an explicit credential on the actor and is never stored | Proposed | Identity is an explicit `Credential` on the `Actor` for each call, supplied by the application and never stored; no ambient identity | Applicable SD-001 qualification rows |
| ADR-022: Independently consumable interfaces in one repository | Proposed | One repository with separately installable artifacts and enforced public dependency directions (FR-65 to FR-70, NFR-9) | Applicable SD-002 qualification rows |
| ADR-006/007/008/013 | Accepted; unchanged by runner selection | Licensing, contributions, reference clients and the Gateway profile | Applicable SD-001 qualification rows |
| ADR-009: SQLite store uses the standard library in worker threads | Accepted; narrowed by ADR-020 | Governs the optional SQLite store only; ADR-020 makes SQLite optional, not a default | Applicable SD-001 qualification rows |
| ADR-016/017 | Proposed | Trusted extension and optional scope-kind boundaries | Applicable SD-001 qualification rows |

Runtime choice does not select every Harness capability or every backend. A failed profile test first requires an adapter fix or a documented supported-subset limit. Reopen Agent only for a demonstrated semantic failure or a concrete maintenance comparison; an optional SDK or naming mismatch is not that evidence.


Optional archive composition stays outside Agent execution: independent ArchiveSource/ArchiveSink
ports feed caller-authorized tier reads and an explicit application-scheduled export helper.
ArchiveBundle carries immutable facts and reference-complete content; InMemoryArchive is a bounded
volatile reference adapter. Restoration rechecks current payload/restore policy and prepares content
before atomic journal projection, retaining original pending/effect/closure evidence. Derived reads
retain partial status, and cached content confers no authority. Scheduling/eviction belongs to the
application; optional history and archive dependencies never replace execution fencing or intent.


Caller-aware database access uses an explicit SessionStore.for_actor facade, never ambient
ContextVars or owner-cached tokens. SessionAccess and owned jobs bind each present caller; leased
handles keep that binding for append/heartbeat/release. The database root owns namespace/resource
lifetime and an injected async acquisition source; applications own pools, roles/RLS and selected
maintenance identity. SQL owner predicates remain mandatory. Multiple facades/roots for one stable
namespace share actual-worker ownership. PostgresHistory keeps its own content port and caller
binding, with content-before-reference independent of journal transactions.


The first optional PostgreSQL18 adapter is now authoritative content history only. DatabaseRoot
borrows application connections and owns short idle-started transactions; migration is explicit.
It validates logged ordinary tables, column/primary-key profiles, revision/checksum, namespace and
fsync/full_page_writes/synchronous_commit settings. Canonical byte envelopes preserve supported
payload semantics. Finite waits retain actual I/O; uncertain source release cannot authorize a
repeat effect. Namespace registration survives outstanding workers and repeated old-root close.
The existing JSONL journal can reference PostgresHistory without combining their transactions.
The history-only checkpoint does not establish execution-store or cross-process capability;
the public composition qualification is described below.


Revision2 adds internal transactional session/entry/projection/index/feed primitives and explicit
managed revision1 upgrades, retaining the history namespace and canonical bytes. A shared pure
reducer supplies local and SQL metadata, pending/source lookup, effect ledger and physical-attempt
usage semantics. SQL appends commit facts, metadata, counters and retained changes together;
equal keys preserve the original entry and sequence. Exact archive retries compare reconstructed
identity and journal facts. Bounded pending reads use indexes without transcript hydration. These
primitives confer no public PostgresSessionStore or cross-process lease guarantee. Complete-port
reads, server-time generations, stale-writer refusal and real-process recovery are the next gate.


The internal SQL read spine shares the pure metadata cursor codec with local stores. Owner-head
shared locks serialize snapshots and paged reads against semantic writes; summaries, entry groups,
unknown effects and retained changes come from indexes, without history hydration. Canonical
summary/projection/entry bytes and pending source identity are checked before return. Untrusted
cached status/ref/title/tags stay in SQL boolean comparisons; lease and pending invocation bytes
share the envelope transfer bound. Metadata validation uses finite parameter groups. Polling reads
owner-sequence prefixes independently of session filtering, detects retention/sequence gaps, and
stops at a byte boundary without advancing past an oversized event. Public lease/fencing and
maintenance composition remain a separate qualification gate.


The optional PostgresSessionStore now composes the revision2 journal, indexed reads, bounded
persisted feeds and server-time holder/generation fences. Caller facades preserve present
acquisition identity. Explicit global maintenance recovery keeps its actor separate from target
row ownership; owner-only recovery is an optional adapter extension. Applications retain pools,
credentials, roles/RLS setup and downstream effect fencing. Recovery is bounded and atomic.
Leased handles hold a bounded verified prefix, stage derivatives outside database resources and
seal uncertainty before further dispatch. Root-local worker admission gates share concrete actual
worker tracking, so one root can close without closing siblings or detaching physical work.
Separate-client-process and paired SQL Agent journeys qualify the selected PostgreSQL18 profile;
arbitrary deployment policy, external exactly-once behavior, power-cut proof, embedded lifecycle
and performance targets require their own evidence.


The optional embedded server owns an explicit local subprocess lifetime around the selected
PostgreSQL18 binaries, not pgserver's cached server singleton. Its data-directory lock and managed
marker confer only local helper ownership. Persistent data, explicit runtime directories and
registered DatabaseRoots avoid hidden pool or role ownership. Startup and shutdown retain actual
process/acquisition work through caller cancellation; stop follows physical root/worker drain.
Unmanaged or already-running directories refuse instead of adoption. The selected profile is
POSIX/non-root; no external server administration or automatic migration is added.


The scoped C4 main-request runtime now performs explicit Full/Tail projection within Agent's
existing preparation callback. Accepted preparation/use facts bind the logical main model call;
per-physical-attempt rechecks apply to default and custom recorders. The complete original
conversation remains verified history. Tool-free auxiliary summary execution and compatible reuse
now share the existing ModelPort, policy, physical attempts, usage and deadline. Immutable content
precedes atomic compaction/call provenance; accepted positions precede derived materialization.
The shared attachment metadata codec projects refs to text within the original message role.
Agent-derived history must equal the complete current authorized projection before Engine restores
original refs. Tool results are independently copied before guards; withheld output clears refs and
provider hooks can only remove refs. Summary inputs carry metadata inside untrusted source JSON.
Artifact storage, retrieval and native media transport belong to separately composed profiles.
The optional compatible adapter now shares native SDK serialization with an offline estimator.
Explicit local vocabulary/profile inputs and tiktoken stay in the optional adapter closure. Estimates
cover complete native JSON plus configured framing and are labelled approximate. Bounded CPU
admission and cancellation-resistant executor completion retain Engine session ownership until actual
exit. Context conformance suites use that existing Worker ownership for factory lifetime after
caller deadlines. Physical egress rebuilds headers from explicit URL/body, identity and correlation;
ambient SDK headers confer no configuration or authority at that boundary. Streaming, server-specific
framing and broader profile/fidelity qualification remain work; no second Agent loop exists.

The model boundary separates structural response bounds from executable terminal validation. Known
accepted incomplete text stops the public Agent request before SDK success conversion, with original
text/status and usage in journal/history and no call manifests. Client outcome reconstruction uses
its existing bounded authorized hydration for these results, including request-id retries after reopen.
Cancellation and unknown journal acknowledgments retain their existing meanings. A narrow validated unknown-terminal fallback preserves independently bounded/recorded unknown
responses rejected by SDK normalization as incomplete evidence; it claims no SDK parity and never
rewrites captured bytes or grants execution. Audit metadata keeps
the closed incomplete statuses without exposing text. Provisional delivery remains a separate bounded
SessionService concern; this checkpoint introduces no second runner or live broker.

Model-port version 3 checks strict frame copies, scoped claimed identity, consistent effective
attempt state and exact delta/terminal text using bounded incremental UTF-8 work. Request scope and
identity state are immutable scalar snapshots. Scripted and replay doubles preserve explicit text
boundaries once; the native streaming adapter carries the successful transport identity. No
frame identity is itself proof of accepted start or permission to disclose live text. The following
Engine/SessionService integration must own that verification, current access and bounded delivery.
