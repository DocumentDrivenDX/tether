---
ddx:
  id: SD-001
  type: solution-design
  activity: design
  status: draft
  owner: Erik LaBianca
  updated: 2026-12-25
  authoring:
    home: repo
  links:
    - id: SPIKE-004
      kind: informed_by
    - id: SPIKE-003
      kind: informed_by
    - id: prd
      kind: informed_by
    - id: architecture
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
    - id: CONTRACT-001
      kind: informed_by
    - id: CONTRACT-002
      kind: informed_by
    - id: CONTRACT-003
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
      kind: informed_by
    - id: concerns
      kind: informed_by
---

# SD-001: The Tether Library Design and Build Plan

**Feature**: all subsystems of the [PRD](../../01-frame/prd.md) (feature specifications `FEAT-001` to `FEAT-012` are written in `frame`). **Artifact**: `docs/helix/02-design/solution-designs/SD-001-tether-library-design-and-build-plan.md`

## Scope

- Feature-level design for the whole library: the selected Agent runtime integration and invariant facade, the session service, the live stores and archives, the client API, telemetry, the test kit, and the reference clients, and the order in which they are built.
- Not in scope: story-level designs (technical designs per slice, written when a slice starts), the first downstream platform's adoption work, and any server adapter.
- Governing artifacts: the PRD, the architecture, ADR-001 to ADR-021, CONTRACT-001 to CONTRACT-005, SPIKE-001 through SPIKE-004, and `concerns.md`.

## Requirements Mapping

### Functional Requirements

| Requirement | Technical capability / owner | Qualification | Priority |
|---|---|---|---|
| FR-1 to FR-5, FR-38, FR-49 | Agent runner, governed ModelPort/native-compatible adapter, terminal/stream bounds and current identity | Q1/Q2 | P0 |
| FR-6 to FR-10, FR-42 | SDK typed tools behind Tether registry, normalization, provider/approval/intent/result gates | Q1/Q5 | P0 |
| FR-11 to FR-14, FR-16, FR-34, FR-40, FR-41 | Session journal/history, lease, create/send deduplication, archive/restore and recovery | Q4 | P0 |
| FR-15 | Destination-scoped source/reference fork | Store/history suites when delivered | P2 |
| FR-17 to FR-20, FR-48 | Owner-scoped Client, atomic snapshots, pending/effect commands and bounded follow/reconnect | Q6 | P0 |
| FR-21 | Measured Client budgets and regression baselines | Q6 | P1 |
| FR-22, FR-23, FR-25 | Content-free tracer/audit and complete/incomplete per-attempt usage | Q7 | P0 |
| FR-24 | Optional loopback OTel exporter (`otel` extra) | Q7 loopback receiver proof; remote collectors unqualified | P1 |
| FR-26, FR-27 | Policy, retrieval, scope, provider and result-guard mediation with no-op dummies | Q1/Q3/Q7 | P0 |
| FR-28 | Public-port doubles/conformance, fabricated cassettes, deterministic replay and Agent regression harness | Q0/Q1/Q8 | P0 |
| FR-29, FR-30, FR-33 | CLI/TUI over Client; offline scripted Model and durable JSONL reference profile | Q0/Q4/Q6 | P0 |
| FR-31, FR-32, FR-36 | Selected slim runtime, qualified extras, license and contribution metadata | Q0/Q8 | P0 |
| FR-35, FR-45 | Source-addressed full/recent/summary context, estimators and governed auxiliary calls | Q3 | P0 |
| FR-37 | Opt-in recovery with explicitly supplied current identity | Q4 extension cases | P1 |
| FR-39, FR-43, FR-51 | Databricks profile, authoritative external model exchanges and writable supplement | Q9 | P1 |
| FR-44, FR-46 | Unknown-effect barrier and authorized manual resolution; target reconciler separately optional | Q1/Q4 | P0 (reconciler P1) |
| FR-47 | Actual synchronous-worker lifetime, capacity and replacement-work refusal | Q5 | P0 |
| FR-50, FR-52, FR-53 | HistoryProvider, local JSONL, verified SDK derivatives, physical attempts/receipts, bounded readiness and access control | Q2/Q3/Q4/Q6 | P0 |

### NFR Impact on Architecture

| NFR | Requirement | Architectural Impact | Design Decision |
|-----|------------|---------------------|-----------------|
| Concurrency | Many sessions, cancellation, no blocking | Async throughout; offload; structured task ownership by `Tether` | ADR-001 |
| Performance | Fast list, page, follow at scale | Summaries, keyset cursors, delta feed, bounded queues | ADR-004 |
| Reliability | No lost or duplicated committed step after a crash; no automatic rerun of an unsafe tool; an unknown outcome is explicit | Per-step atomic commit, lease with fencing, idempotent keys, intent before effect, the resume planner, declared store capabilities | ADR-005, ADR-010, ADR-014, ADR-019 |
| Provider independence | Provider-SDK-free public core/base with selected slim runtime; isolated optional provider SDK adapters; the Databricks gateway supported, never required | Port boundaries, qualified adapter extras, the Databricks profile | ADR-012, ADR-013 |
| Storage separation | Hot and cold needs met by different stores; a platform log usable as an archive | Live store and archive ports with capabilities | ADR-019, ADR-020 |
| Security | No content in telemetry; fail closed; engine invariants hold against a buggy extension | Content-free spans and audit, scrubbed adapter errors, gate order fixed by the engine, approval bound to an invocation, an explicit trust model | ADR-015, ADR-016, CONTRACT-002 sections 7 to 9 |
| Testability | Loop tested alone | Ports with dummies; cassettes; conformance suites | ADR-003 |

## Solution Approaches

### Approach 1: Concrete loop/store/client without replaceable boundaries

Rejected. It does not preserve the embedding, testability and policy/storage substitution requirements.

### Approach 2: Pydantic AI Agent with Tether invariant integration (selected)

Reuse iteration, typed dispatch/output, deferral, bounded correction and conversation bookkeeping. Reuse model/provider mapping through governed adapters. Tether owns current policy, stable invocation/approval bindings, commit/frontier decisions, source history, recovery and Client behavior. SPIKE-003/004 establish public integration seams; the remaining qualification is listed below. Integration/version maintenance remains real work, but the tested adapter defects were corrected without another loop.

### Approach 3: Owned execution loop with direct or owned model clients

Not selected. A direct model API can remove transport work, but an owned driver would still duplicate Agent iteration/dispatch/state machinery. No functional necessity or measured complexity advantage has been demonstrated. Revisit only on a concrete failed requirement or total-maintenance case through ADR-003; do not build this as a parallel hedge.

**Selected Approach**: Approach 2 under accepted ADR-002/003. pydantic-ai-slim is the provider-neutral runtime dependency; native provider SDKs remain selected optional extras under ADR-012. This is the implementation direction, not a claim that every production profile is qualified. Harness context/store components are independently assessed; no whole-Harness adoption or second recovery ledger is selected.

## Domain Model

```mermaid
erDiagram
    SESSION ||--|{ ENTRY : "is a log of"
    SESSION ||--|| SUMMARY : "is projected to"
    SESSION ||--o| LEASE : "may hold"
    SESSION ||--o| APP_REF : "is referenced by"
    SESSION }o--o| ARCHIVE_RECORD : "may be archived as"
    ENTRY ||--o| INTENT : "records before effectful or replay-unsafe tools"
    INTENT ||--o| APPROVAL : "may be bound to"
    SESSION ||--o{ TURN : "runs"
    TURN ||--|{ STEP : "commits"
    STEP ||--|{ ENTRY : "appends"
    ENTRY ||--o| CHANGE_RECORD : "is announced by"
    SESSION }o--o{ AGENT_SPEC : "pins"
    AGENT_SPEC ||--o{ TOOL : "names"
    PROVIDER ||--o{ TOOL : "offers"
    PROVIDER ||--o{ CAPABILITY : "supplies"
    STEP ||--|| DECISION : "is decided by"
    DECISION ||--|| AUDIT_ENTRY : "is recorded as"
```

### Business Rules
1. **One decision point**: every model call, tool call, retrieval, engagement, and widening is decided by the policy port and recorded, allowed or denied.
2. **Gates are the engine's**: a provider narrows (refuses, hides, redacts) and never widens; a failing hook closes.
3. **A step is one commit**: its entries, the summary update, and the change records are atomic before the next step starts, and durable on a store that declares durability.
4. **The log is the truth**: summaries and the feed are projections that cannot disagree with it.
5. **One turn per session**: a lease with a heartbeat enforces it; an expired lease is an interrupted turn.
6. **Content stays out of telemetry**: spans and audit entries carry identifiers, sizes, and reasons.
7. **The core reads no environment**: an application builds configuration and passes it in.
8. **Intent before effect**: every effectful or replay-unsafe tool records intent before dispatch; an unknown effect blocks new effectful invocations. Recovery may retry a replay-safe invocation only under its original id and unchanged digest, through current gates.
9. **An approval is bound**: to one invocation, its arguments, and its tool definition; it satisfies only the approval gate.
10. **One owner per kind of state**: the application holds a reference to a session and never a second transcript (ADR-018).
11. **Archiving is off the turn path**: a derived archive is read-only, partial, and reports pending, denied, or unavailable, never empty.

## System Decomposition

### Component: Types and ports
- **Purpose**: The payload types and the `Protocol` classes every other component builds on.
- **Responsibilities**: Frozen, validated models; the port definitions; no I/O.
- **Requirements Addressed**: FR-2, FR-6, FR-11, FR-17 to FR-20, FR-26
- **Interfaces**: CONTRACT-001 to CONTRACT-003.
- **Owned by TDs**: Slices 1 to 3.

### Component: Model adapters and doubles
- **Purpose**: Implementations of the model port.
- **Responsibilities**: The selected Pydantic AI native/compatible model adapter behind ModelPort; shared runtime codecs, strict terminal/wire limits, current identity, physical attempt tags/receipts and scrubbed errors. The compatible profile configures this integration; it does not build another HTTPX protocol parser. Custom Model integration is reserved for demonstrated adapter gaps. Scripted/recording/replay doubles remain provider-free.
- **Requirements Addressed**: FR-2 to FR-5, FR-28
- **Interfaces**: CONTRACT-001.
- **Owned by TDs**: Slice 1.

### Component: Engine
- **Purpose**: Enforces Tether invariants around the selected Agent runner.
- **Responsibilities**: Tether-owned callbacks implement spec/policy/context/provider/guard order, normalized approval bindings, intent/result acceptance, unknown-effect barriers and recovery decisions. tether.runtime.pydantic_ai supplies public Agent execution and shared SDK codecs with fixed trusted capabilities. No general-purpose graph is reimplemented. Worker accounting remains Tether integration; CONTRACT-004 separates source-addressed context planning from execution authority.
- **Requirements Addressed**: FR-1, FR-6 to FR-10, FR-22 to FR-27, FR-34, FR-42
- **Interfaces**: CONTRACT-002.
- **Owned by TDs**: Slices 2 and 7.

### Component: Session service
- **Purpose**: The session log's owner in the process, and the live change feed.
- **Responsibilities**: Turn tasks, the lease and recovery, summaries, the change bus, idempotent create and send, `Tether`, `InMemoryStore`, `InMemoryArchive`.
- **Requirements Addressed**: FR-11 to FR-14, FR-16, FR-19, FR-34, FR-41
- **Interfaces**: CONTRACT-003.
- **Owned by TDs**: Slices 3 and 9.

### Component: Live stores and archives
- **Purpose**: Persistence behind the two storage ports, each declaring its capabilities.
- **Responsibilities**: Local JSONL journal/history and in-memory doubles; Postgres transactions/leases/feed and optional embedded server; optional SQLite; reference-complete archive/restore and supplemental legacy import. GatewayHistory is authoritative external exchange content, not the archive or execution authority.
- **Requirements Addressed**: FR-16, FR-40, FR-43
- **Interfaces**: CONTRACT-003 sections 3 and 4.
- **Owned by TDs**: Slices 5 and 11.

### Component: Client API
- **Purpose**: The UI boundary.
- **Responsibilities**: List, get, entries, follow, commands; the benchmark suite.
- **Requirements Addressed**: FR-17 to FR-21
- **Interfaces**: CONTRACT-003 section 5.
- **Owned by TDs**: Slice 4.

### Component: Telemetry
- **Purpose**: Spans, audit entries, and usage.
- **Responsibilities**: The tracer and audit ports, the OTel adapter, the content test.
- **Requirements Addressed**: FR-22 to FR-25
- **Interfaces**: CONTRACT-002 section 6.
- **Owned by TDs**: Slice 6.

### Component: Test kit
- **Purpose**: A dummy for every port, the conformance suites, cassettes, the replay driver, and benchmarks.
- **Requirements Addressed**: FR-28
- **Owned by TDs**: Slices 1 to 6.

### Component: Reference clients
- **Purpose**: A command-line client and a terminal UI for development and testing.
- **Requirements Addressed**: FR-29, FR-30
- **Owned by TDs**: Slice 8.

### Component Interactions

```mermaid
graph TD
    CLI[CLI / TUI / an application's interface] --> Client[Client API]
    Client --> Tether[Session service: Tether]
    Tether --> Engine
    Tether --> Store[(Live store port)]
    Tether -.-> Archive[(Archive ports)]
    Engine --> Runtime[Internal Agent integration]
    Runtime --> Agent[Pydantic AI Agent]
    Agent --> Model[Governed model port]
    Engine --> Policy[Policy / scope / guards ports]
    Engine --> Providers
    Engine --> Telemetry[Tracer / audit ports]
    Store --> Bus[Change bus]
    Bus --> Client
    Model --> Compat[Qualified native or compatible Pydantic AI adapter]
    Store --> Pg[Postgres store, optional embedded]
    Store --> Mem[In-memory store]
    Archive --> Derived[Derived archive over inference tables]
    Telemetry --> Otel[OTel adapter]
```

## Technology Rationale

| Layer | Choice | Why | Alternatives Rejected |
|-------|--------|-----|----------------------|
| Language | Python 3.11 and later | Direct embedding of Python tools and application objects; browser transport stays in the existing application (ADR-003) | TypeScript harness or dual runtimes; accept the cross-language browser contract |
| Models and ports | `pydantic` v2 frozen models, `typing.Protocol` | Validation and JSON Schema for tools; structural typing for ports that tests implement | Dataclasses (no validation); abstract base classes |
| Concurrency | `asyncio` with `anyio` for offload and cancellation scopes | ADR-001 | Threads per turn; a sync and an async twin |
| Runner/model integration | Pydantic AI Agent and model reuse behind Tether contracts | ADR-002/003/012; SPIKE-003/004 public boundary evidence | Owned loop/default HTTPX client not selected; qualify release profiles and closures |
| Stores | Local JSONL execution journal plus JsonlHistory by default; in-memory for explicit volatile use; optional Postgres for multiple processes; optional SQLite for several processes sharing one file on this computer, not a network file system | Separate execution/content authorities and qualified durability profiles (ADR-009/018/019/020, CONTRACT-003/005) | SQLite as the only durable store; a server database with no embedded option |
| Packaging | One distribution with extras, `uv`, `hatchling` with `uv-dynamic-versioning` | The `python-uv` concern; one install for users | Several distributions (premature) |
| Boundary gate | `scripts/check_layers.py` and a clean-environment run | A repository script and an undeclared-import test | A third-party import checker |

### Application integration boundary

Retain the existing Databricks Apps server and its UI transport. The library exposes `Client` to that process; it does not add an AgentKit server, another supervisor, or a second TypeScript implementation. No AgentKit integration or comparative-wrapper experiment is a release dependency. Revisit adoption only through the concrete replacement/deletion criterion in ADR-003.

## Staged Build Plan

Agent is selected. Deliver one runtime integration; do not schedule an owned loop, parallel runner comparison or default owned HTTPX client. The SPIKE-004 fixtures are regression seeds and executable evidence, not production store/codec implementations. Port only inspected/scrubbed reusable behavior and its tests; a downstream application's characterization scenarios constrain parity, not runner ownership.

Journal facts, source history and derived SDK state remain separate. Local JSONL is the reference durable default; generic history/readiness/correlation is P0. Gateway profile delivery/live qualification remains P1. Basic authorization, approval and intent-before-effect apply from the first executable tool path, including demos; later slices qualify those guarantees rather than introduce them late.

Each slice leaves a buildable/tested subset. Support claims name the actual qualified version/profile. Release 0.1 requires every P0 acceptance gate; a selected optional extra cannot claim support until its profile gate passes.

| Slice | Does | Verifiable outcome / dependencies |
|---|---|---|
| 0. Scaffold and runtime lock | Packaging/typing/lint/CI/licenses, selected slim dependency and named import boundaries; AGENTS.md aligned with ADR-002/003/012. Scaffold implementation and bounded Q0 evidence: [execution record](../evidence/slice-0-execution-20261023.json) | Q0: clean base, offline imports/demo path, forbidden-import negative controls; exact lock and Python matrix recorded |
| 1. Agent/model integration and doubles | Runtime bridge/shared codecs, Tether ModelPort integration, qualified Pydantic native-compatible adapter, scripted/recording/replay doubles | Q1/Q2 foundation: no vendor types escape; strict terminal/structure limits before tools; every real attempt mediated; no owned protocol stack |
| 2. Gated tool execution | Tether registry/providers/policy, normalized validation/approval, guard/result/intent callbacks and fixed serial Agent composition | Q1: characterization scenarios and SPIKE-004 regressions; denied/failed/unknown commits prevent dependent dispatch. Volatile doubles make no restart claim |
| 3. Session and local history foundations | In-memory doubles plus local JSONL journal/history, references, accepted SDK checkpoint codecs, summary/feed atomicity, lease, deduplication and archive/restore | Q3/Q4 foundation: originals and derivative state stay distinct; lifecycle/projection consistency; never adopt fixture files as production storage |
| 4. Client API | List/page/history/call_detail/effects, atomic snapshot/follow, pending approval, confirm/cancel/close/update/resolve | Q6 owner/read-policy/race/retention/bounds suites; initial workload baselines, proposed budgets explicit |
| 5. Postgres profile | Production transactions, leases/fencing/feed, pool/migrations and optional embedded server | Q4 required multiprocess profile: cross-process takeover, stale writes, unknown acknowledgments and restart; explicit embedded startup measurements |
| 6. Telemetry and usage | Metadata-only tracer/audit/no-op default, per-attempt/purpose usage, optional OTel adapter | Q7: no prompt/tool/credential leakage, missing usage preserved; exporter claims require real receiver proof |
| 7. Governance extensions | Scope binding, spec resolution, narrow-only providers, result guards and optional heuristic packages | Q1/Q3: failure/refusal/mutation/definition/READ_SESSION matrix and no bypass through SDK capability composition |
| 8. Reference clients | Standard-library CLI and Textual TUI over Client, provider-free scripted model, durable local JSONL reference demo | Q0/Q4/Q6: installed offline journeys, readable approval/unknown/context exhaustion, pseudo-terminal UI, timed quickstart; depends on qualified local storage before durability claims |
| 9. Recovery and actual workers | Journal-derived interrupted-state planner feeding Agent, immutable intent reuse, unknown barrier/manual resolution, bounded resume chains and actual executor lifetime | Q4/Q5: unsafe non-idempotent effects never replay automatically, safe attempts reuse original id/digests, worker exit retains capacity/session busy, bounded shutdown and no stale callbacks |
| 9a. Context and stream/outcome qualification | Full/Tail/SummarizingContext through source-addressed validation, estimators and governed summary model calls; selected streaming profile | Q2/Q3: complete/protected coverage, no altered raw proposals, full payload fit, summary failure/commit/restart matrix, provisional reset and terminal fragmentation/cancellation |
| 9b. History and attempt qualification | Production JSONL file fault tests, immutable codecs/hashes/links, physical recorder, controlled external-source delay/denial/partial/ambiguity | Q2/Q3/Q4: content-before-ref, torn/unknown writes, index rebuild, multiple invocations/receipts, owner/current read checks and unavailable-source restart behavior. Live Gateway delivery stays slice 11 |
| 10. Release 0.1 | Installed artifact/docs, license/contribution metadata, public consumer-shaped journeys and declared support matrix | All P0 gates below pass on the selected release source; profile/version/subset evidence retained. First downstream adoption follows publication and does not gate 0.1. No unsupported native/optional integration is implied by the Agent choice |
| 10a. Next consumer contracts and compatibility | FR-54 to FR-64: coherent CONTRACT-002/003/005 proposal, settlement/shared-transaction design, defaults/dependency/naming compatibility and owner decisions | Shipped in v0.2.0 ([publication receipt](../../03-test/evidence/release-020-publication-20261106.md)); executed tests are mapped in TP-001. No adoption requirement is promoted into 0.1 P0 |
| 11. Gateway profile (P1) | Databricks route/tier/current identity, exact tag/header/invocation mapping, caller-authorized GatewayHistory plus writable supplement | Q9 live fabricated evidence, bounded SQL/retention/access/readiness behavior; no denied caller fallback and no row-derived execution authority |
| 12. Target reconcilers (P1) | Optional read-only tool-specific evidence adapters over existing manual resolve. The development source runs an optional tool check on explicit resume and settles only through resolve | Q4 qualification of every adapter remains open; reconciliation never dispatches a tool or bypasses the effect barrier |

Slice 1 implementation and scoped qualification are recorded in [the execution record](../evidence/slice-1-execution-20261023.json).
It covers the actual Agent bridge, ModelPort doubles/codecs and the native compatible text/tool
subset over fabricated HTTPX2 transports. That slice did not complete Q1/Q2/Q3: gated dispatch,
correction/structured-output paths, durable source/checkpoint binding, streaming and live profile
proof remain assigned to the slices above. No alternate runner is selected.

Slice 2 implementation and bounded qualification are recorded in [its execution record](../evidence/slice-2-execution-20261023.json).
The actual Agent now uses Tether's pinned registry, normalized argument/source bindings,
current policy/provider/approval/guard gates and acknowledged intent/result commits. Serial
batches stop at pending approval; continuation uses Agent's public deferred API and re-enters
the gates. Volatile journal and message-history subsets support fabricated faults, not restart
or fenced-store guarantees. Full HistoryProvider readiness/exchanges, durable approval recovery,
safe same-invocation recovery/manual resolution, scope/spec resolver integration and telemetry
remain assigned to later slices. No integration finding justifies an alternate runner.

**Characterization scenarios (slice 2)**: plain answer; allowed/denied/scope-required tool; invalid arguments; typed failure; step limit; model denial/outage/cancellation; approval approved/declined/expired/superseded; always-ask tool; result guard refusal; narrow-only hidden/redacted provider output; failing hook; current read revocation. Add digest/default/coercion changes, forged SDK success, invalid terminals and uncertain commit regressions from SPIKE-004.

Slice 3 implementation and bounded qualification are recorded in [its execution record](../evidence/slice-3-execution-20261023.json).
Local JSONL journal/history now provide checksummed batches, accepted-prefix witnesses, owner-scoped
projections, in-writer lease fencing, archive closure and pending-approval reconstruction through
Agent from current authorized originals and supplied pinned specs. File faults and process exit
are qualified locally; actual power-cut behavior, multiprocess Postgres, full Client, manual effect
resolution and complete started-invocation recovery remain later work. No cached SDK state is
authority and no finding requires a second loop.

Slice 4 is in progress. Its versioned owner/principal, payload-read and loop-affinity
prerequisites and shared store query/update/effect/feed surfaces have local execution evidence
in [the release execution record](../evidence/release-execution-20261023.json). This does not
complete the full Client API. Owner-bound metadata/history/physical-attempt/pending reads now
use current authorization, verified history and finite explicit limits. Aggregate payload
permission is rechecked before disclosure; denial preserves receipts and redacts all raw
observations. Async composition enforces loop affinity, rejects weaker/unqualified recovery
history and retains root ownership until actual workers exit. SDK instrumentation is explicitly
disabled against ambient `Agent.instrument_all` configuration. Persisted follow now has bounded
independent replay workers, owner watermark capture, per-variant current policy, whole-commit
markers and retained-window reset. Shutdown wakes idle followers and handles canceled/timed-out
follower cleanup. Client send/cancel now run as bounded Tether-owned tasks, return after atomic
acceptance, and shield the task from consumer-wait cancellation. Canonical request retries are
checked again under the lease; completed/restarted outcomes come from current authorized
originals and pending inspection, not cached task content. A finite read deadline begins after
execution. Lease heartbeats are supervised and stopped cooperatively so in-flight journal writes
finish before lease release; bounded shutdown retains ownership through deferred cleanup.
Real root/composition restart retries, stale handle cancellation and post-acceptance setup failure
have source regressions. External active-turn result following remains unqualified; selected
local recovery reports interrupted state, and result lookup without a local task refuses a still
running turn. Client confirmation now checks journal pending facts before cached Run state,
accepts decisions and the running projection atomically, and returns a shielded owned handle
before fallible continuation. Continuing requests refresh current principal/credential; the
logical turn count is unchanged. Late/concurrent answers cannot repeat execution. Retained
successful send handles follow an accepted continuation; journal result lookup refuses an old
terminal while a newer continuation is running. Informational approval notes are bounded
immutable history outside executable inputs, audit text and automatic model input. Client create/update now use bounded copied owner-scoped requests,
reference-idempotent creation, store-owned lease serialization and current read authorization.
Title omission preserves the value; explicit None clears it. Public settings cannot replace
binder-managed held context; governed binding remains a separate extension seam.
Client close now seals incomplete/pending groups and commits closure atomically after content
preparation and current policy checks. It refuses active turns, actual live workers and unresolved
effects, with repeat-close idempotency and closed-session read access. Cancellation projects as
idle/nonresumable, distinct from interruption (ADR-010). Manual resolution now records authorized operator outcomes under the lease without dispatch,
closes missing terminal results as unknown, preserves original evidence, clears the indexed barrier
atomically and rejects conflicting decisions or malformed partial-group refs. Identical retries
remain authorized and mutation-free, including after close/reopen. Volatile history now verifies
the same scoped refs as durable profiles. Resume and remaining command race qualification stay
in this slice; provisional text/reset/coalescing remain slice 9a. The Agent remains the only
model/tool iterator. Full qualification status is in the execution record.

The slice 9 pure recovery planner now classifies journal-derived not-started, started-safe,
started-unsafe, finished and resolved invocations using explicit owning session identity and
immutable tool digest/replay snapshots. It validates dense positions, source scope and interrupted
ancestry, refuses cancellation/supersession crossings, and never hydrates or dispatches. A matching
accepted final-answer source can avoid another model step, subject to executor source verification.
Client/Engine resume now accepts a durable fenced interrupted session after current read/resume
policy and source verification, then uses Agent's public deferred-result continuation. Safe retries
retain original invocation/intent identity and reenter every gate; unsafe starts close unknown.
Pending approval rebinding grants no approval; changed bindings close invalid. Step and resume-chain
budgets include prior phases and prepared unaccepted model attempts. Invocation group evidence keeps
its original proposal turn; retry-attempt facts belong to the recovery phase. Actual executor futures
share root/session ownership across Engines and pending inspection; root shutdown retains the lock
until actual exit. Local prefix/reopen journeys qualify this subset. Full recovery/property faults,
Client archive composition is implemented below; remaining complete-profile race/performance qualification still precedes closing slices 4/9. Consumer recovery
entry seams were inspected; no tested standalone planner was available to port.

### Consumer boundary review and implementation plan

The consumer integration review identifies missing extension seams, not a reason to replace
Agent or import an application's workflow into core. Apply ADR-017's membership test and
ADR-018's state ownership. The feedback's pre-implementation baseline does not describe the
current source; individual asks still need contract and executable qualification.

This is a plan for contract amendments and implementation. The seams for FR-54 to FR-64
shipped in v0.2.0; a seam below outside that release is a proposal, not a current API guarantee. Before their implementation, amend the named contracts and governing
architecture/ADRs where necessary; then add a dummy, conformance cases and failure evidence.
Existing release priorities stand unless a requirement is explicitly promoted. An adoption
blocker for one consumer is distinct from a universal release blocker. The owner has placed
the consumer contract/compatibility slice immediately after 0.1, before adoption or other
P1 enhancements. That slice shipped in v0.2.0 with CONTRACT-002/003/005 paragraphs for its
eight seams. The canonical build plan records the sequence and required refusal/crash evidence.

| Ask | Boundary and minimum work | Sequence / qualification |
|---|---|---|
| Distinct session owner and model principal | Core identity binding; retain owner/policy subject and explicit caller credentials, allow separately verified model principal; no persona model | Before slice 4: CONTRACT-001/002/003; distinct owner/principal and concurrent credential tests |
| Event-loop affinity | Core lifecycle; bind async composition to one running loop; thread bridges submit to it, never reuse async pools across loops | Before slice 4: CONTRACT-003; wrong-loop refusal and bounded close |
| Payload-specific permission | Core read boundary; exchange payload disclosure needs additional current authorization while metadata remains independently readable; reachable refs and owner checks remain mandatory | Slice 4: CONTRACT-002/003/005; metadata allowed/payload denied, revoked reads and archive closure tests; decide original transcript distinction explicitly |
| Client-origin tool invocation | Generic command through the same lease, validation, policy, source binding and intent/result path; no model call; approval-required refuses | Slice 10a / FR-54: accept CONTRACT-002/003 paragraphs before source; prove no bypass or fabricated model provenance |
| Leased preparation | Bounded async seam before first model request, after accepted-input deduplication; application prepares attachments and domain state | Slice 10a / FR-55: CONTRACT-002/003; cancellation, lease loss, retry and changed-input tests; accepted text/attachment identity cannot mutate silently |
| Edited approval | Optional trusted argument-transform seam; preserve proposal, shown values and exact executable values with independent digests and renewed gates | Slice 10a / FR-60: CONTRACT-002/003; semantic restriction belongs to tool/provider; structural JSON subset is no safety proof |
| Batch approval | Optional bounded command convenience, independent single-use invocation bindings and serial execution | Adoption enhancement; existing serial answers cover demonstrated consumer behavior; concurrent/partial answer races before claiming support |
| Staged application writes | Generic durable settlement seam; application owns participant semantics, content and retention | Slice 10a / FR-56: CONTRACT-002/003/005; durable decision plus idempotent reconciliation or selected same-transaction participant; crash at every frontier |
| Explicit spec transitions | Generic authorized transition between completed call groups; application owns engagement/routing | Slice 10a / FR-57: CONTRACT-002/003; pin digest/version, close/refuse outstanding old-spec calls and invalidate incompatible approvals |
| Runtime registry publication | Immutable generation snapshots, atomic publication and pinned active invocations; policy revocation remains current | Slice 10a / FR-58: CONTRACT-002/003; replace/remove during execution and pending approval. Existing hidden-tools seam handles visibility within a registered superset |
| Auxiliary model calls | Mediated purpose/profile calls using current read/model policy, caller identity, attempt and usage journal | Slice 10a / FR-59: CONTRACT-002/003; application schedules naming/suggestions with live caller credentials; no mandatory field, job service or authority fallback |
| Postgres authoritative history | Separate ports, shared-root transaction default (shipped in v0.2.0), explicit put-before-ref across independent backends | Slice 10a / FR-61: CONTRACT-003/005; transaction failure table, atomic rejection/unknown acknowledgment and exact history binding evidence |
| Schema and migrations | Postgres adapter owns configurable validated schema, version checks and exportable SQL; application chooses migration tooling | Slice 5: explicit migration invocation, no migration during ordinary client construction; decide and qualify an optional plain-SQL profile excluding stored functions, triggers and PL/pgSQL |
| Scoped database connections | Adapter connection-acquisition seam with verified actor/session context | Slice 5: application owns pools, credentials and RLS; keep owner predicates, no broader-role fallback |
| Cross-process live text | Optional bounded live transport beside authoritative persisted feed | Nonblocking cutover enhancement: declare cross-process capability and dropped-event fallback. A second process sees committed entries at step commit; notifications are not durable history |
| Summary business facets | Application bulk enrichment and existing refs/tags first; optional indexed facets require explicit schema/filter/bounds contract | Later enhancement; no arbitrary business records in SessionState or shadow transcript |
| Replace last turn | Optional immutable retraction/projection feature; no deletion of intents, approvals or effects | Nonblocking cutover enhancement; owner choice remains open with post-cutover retraction proposed; refuse unresolved effects; application owns upload cleanup |
| Existing-session import | Optional bounded import with original provenance | Nonblocking cutover enhancement; owner choice remains open; imported pending approval/effect facts never become newly executable authority |
| Defaults package | Composition convenience with finite limits and deterministic profile-based estimator | Slice 10a / FR-62: accept the documented reference-derived defaults and overrides; per-tier capacities come only from the explicit model profile |
| Dependency compatibility | Document the tested 0.1 versions; qualify range boundaries before widening published metadata | Slice 10a / FR-63: consumer resolution, codec/typing/contract and installed boundary evidence; retain exact lock pins |
| Release/distribution | Packaging and versioned support matrix, artifact hashes and selected release channel | Slice 10: installed wheel/sdist journeys; signing/publishing require selected authority and profile, not assumed credentials |
| Telemetry naming | Published 0.1.0 fixes the `tether` span/attribute names; Engine-configurable prefix and attribute namespace shipped in v0.2.0 | Slice 10a / FR-64: qualify nested success/failure/worker naming and preserve canonical metadata-only semantics; exporter claims still require receiver proof |
| Gateway parity | Optional model/history enrichment profile using selected native-client integration | Slice 11 P1: caller-only identity, exact correlation and live fabricated qualification; gateway logs are not the whole original transcript |

**Settlement invariant (implemented in v0.2.0, FR-56):** an ordinary callback before the
result commit can leave an application effect committed with an unknown journal outcome;
a callback after the commit can expose success before that effect exists. Do not describe
either as atomic settlement. A shared-database profile may enlist a bounded participant in
the fenced transaction without exposing a raw connection through generic ToolContext. An
independent-backend profile needs durable stage ids, recorded settlement decisions, idempotent
commit/rollback/reconciliation and explicit uncertainty blocking dependent actions. Browser
delivery cannot be part of a database atomicity guarantee.

**Factual documentation corrections before dependent work:** remove the non-normative
CONTRACT-003 description that implies an existing consumer stores only keys/facts and
reconstructs its original transcript from gateway logs. Correct the discovery assessment's
stale derived-archive/content-by-reference deferral against ADR-018/019 and CONTRACT-005.
Describe RLS as deployment-selected qualification, not an established consumer feature.
Preserve external exchange history as a valid optional profile; do not copy private consumer
implementation details into the public explanation.

**Qualification additions:** use fabricated scenarios for owner/principal separation, edited
argument digests, single-winner answers, registry replacement/revocation, preparation replay
and cancellation, auxiliary calls after closure, metadata/payload permission splits,
settlement crashes and two-process follow with lost live events. Reuse inspected and scrubbed
consumer characterization tests where they test generic behavior; keep its business records,
transport, domain labels, uploads and workflow routing in the application adapter.

**Decisions still owned by the product owner:** whether rewind/import/batch approval are
mandatory for initial cutover; immediate cross-process deltas versus committed-result fallback;
which application settlement profile is required; original transcript versus exchange payload
permissions; release channel/signing authority. These do not block independent slice 3 storage
qualification. They must be explicit before a dependent support claim, rather than silently
promoting every integration request to P0.

### Remaining qualification work

The owner has selected Agent. The entries below qualify production behavior and support claims, rather than reopen that choice. Role ownership identifies who implements/proves a boundary, not a separate team or service. Q0-Q8 cover applicable P0 acceptance; OTel exporter, performance commitment, automatic recovery and optional profiles retain PRD P1 scope. Q9 is Gateway P1.

| Gate | Primary owner / slices | Evidence required before claiming support | Current evidence and release scope |
|---|---|---|---|
| Q0: Runtime/packaging boundary | Runtime/packaging; 0, 1, 8, 10 | Clean slim-only base closure and all selected extras; typed public APIs, lazy optional imports, explicit configuration, offline demo, license notices and Python/OS matrix | No clean-install release audit yet. Seed SDK/Graph 2.59.0 + Pydantic 2.14.1 / Python 3.11.17; pin/qualify shipped versions. Base gate P0 |
| Q1: Agent tools/gates/state integration | Invariant facade/runtime; 1, 2, 7, 9 | Production registry/schema codecs, ordered policy/provider/approval/guard path, current reads, exact normalized dispatch, duplicate/changed/stale/unknown-commit controls, fixed capability composition and sequential batches | Slice 2 adds actual serial Agent dispatch, normalized/default/serializer bindings, approval lifecycle, guards/narrowing, source revocation and rejected/unknown commit regressions. Volatile subset only; durable recovery and full schema/content coverage remain. P0 |
| Q2: Model/transport/stream | Model integration; 1, 9a, 9b | At least the required non-Databricks compatible profile: final wire digest/tags, every SDK retry/fallback/continuation, current identity, distinct receipts, malformed/fragmented/terminal outcomes, cancellation/backoff/deadline and usage completeness | Custom nonstreaming MockTransport only. Native Claude/other installed extras require their own evidence before support; no new loop follows from a transport gap. Required compatible behavior P0 |
| Q3: Context/history codecs | Context/history/runtime; 3, 7, 9a, 9b | Full source coverage/order/protection, all history readiness states, canonical digests/links, source access/revocation, versioned SDK conversion preserving supported provider extension/reasoning/cache/media content or explicitly refusing unsupported codecs, source-bounded summaries through governed ModelPort, final complete-payload estimates and crash/failed-summary behavior | Source/cache binding and basic compaction separation exercised; primitive converter is not full context/media coverage. P0 |
| Q4: Durable stores/recovery | Sessions/stores/history; 3, 5, 9, 9b | Local JSONL and required multiprocess Postgres suites: atomic entries/summary/feed, content-before-ref, rejected/unknown/torn writes, fencing/index rebuild, lifecycle/archive closure, lost checkpoint reconstruction, mixed call groups, resolve races and unsafe/safe process/storage faults | Five process exits on the fixture are not production store or all-frontier recovery proof. Auto-resume/reconcilers retain P1 extensions. Core durability/manual resolve P0 |
| Q5: Actual worker lifetime | Execution/offload; 2, 9 | Real blocking sync tool, cancellation/timeout/lease loss, queued cancellation, permits/session-busy until actual exit, stale writes/completion and finite shutdown | Slice 2 exercises blocking sync cancellation, retained capacity/session-busy, queued cancellation, copied context and finite shutdown. Lease loss, process faults and production lifecycle remain unqualified. P0 |
| Q6: Client and reference journeys | Sessions/Client/CLI/TUI; 4, 8, 10 | Owner-scoped lists without content scans, bounded pages/detail, atomic snapshot/watermark, reconnect/reset/retention/backpressure, close/confirm/resolve races, revocation-safe preview, durable installed demo and public consumer-shaped journeys | Not a complete Client implementation in the spike. Functional journeys P0; downstream adoption is a separate post-release outcome; measured performance commitment P1 |
| Q7: Telemetry/usage | Runtime/telemetry; 6 | Metadata-only errors/spans/gate audit, credentials absent from every content/cassette/diagnostic record, real trace context, no default content instrumentation, known/incomplete usage once per attempt/purpose | Mock credential isolation/usage observations are partial. Base behavior P0; optional exporter needs separate real receiver proof (P1) |
| Q8: Upgrade/replay regression | Runtime/test kit; 0, 1, 10 | Versioned checkpoint/message codecs; unsupported versions explicit; fabricated cassette/response drift; rerun gate/source/effect/attempt tests for each SDK/Graph/Pydantic pin change; no private graph imports | 2.59.0 baseline only; no general upgrade guarantee. Release-selected version P0 |
| Q9: Gateway source profile | Gateway model/history integration; 11 | Live fabricated header/tag/body/request/invocation correspondence, distinct component/full-record hashes, bounded current-caller reads, retention/lag/duplicates/partial/revocation, supplement and no guessed effects | No live Gateway join qualified. P1; cannot claim the optional extra supported until passed |

Every qualification receipt names exact code/dependency/profile versions, selected capabilities, fault point, fabricated scenario, observed effect/dispatch counts, outcome and capture limits. Rejected or missing proof blocks that support claim; fixture checks are not promoted to full conformance. Failure should first be addressed in the adapter/integration. A runner replacement requires the explicit ADR-003 revision criterion.

### Framework review verification

ADR-003 selects Agent. The [framework review](../../00-discover/agent-harness-framework-review.md#current-disposition-after-coordinated-design-reconciliation) informed the alternatives; SPIKE-004 is bounded execution evidence. The following cases remain production acceptance work and map to Q1-Q8, rather than selecting another runner. All inputs, identities, documents, and effects are fabricated.

| Case | Requirement / finding | Primary owner and slice | Proposed acceptance evidence |
|---|---|---|---|
| V-H1. Unsafe effect completes before result commit | FR-14/34/42; H1 | Engine and durable store, slice 9 | A separate process records an observable fabricated effect, then is killed before result append. Intent survives, outcome is unknown, resume never automatically reruns that invocation, and committed entries/summary/feed agree |
| V-H1b. Fresh model call repeats an unresolved effect | FR-42/44; H1 | Engine/policy design before slice 9; reconcile in slice 12 | Model emits an equivalent unsafe action with a new call ID after timeout/error/unknown. Demonstrate the session-wide effectful-call barrier across new ids, arguments and tool names; only authorized recorded resolution clears it, and a new approval alone cannot |
| V-H2. Synchronous tool outlives cancellation | FR-6/20/42; H2 | Engine/offload and durable store, slices 2/5/9 | Block a real worker-thread tool on a controlled barrier, cancel or expire its lease, start a contender, then release the old tool. Show stale writes are rejected and external-effect uncertainty is preserved; prove a permit remains occupied until actual worker exit, queued work can be cancelled, local replacement turns/resolve are refused and shutdown is deadline-bounded |
| V-H3. Approval races and compatibility | FR-8/20/42; H3 | Engine/client, slices 2/4/9 | Duplicate answers have one winner; changed actor rights, arguments or tool digests refuse execution; restart between approval and intent preserves valid approval without skipping authorization |
| V-M1. Bounds and absent usage | FR-1/5/25/26; M1 | Model adapter, engine/policy, slices 1/2/7 | Configured tool/hook deadlines and step limits work; configured policy handles missing usage explicitly. Oversized request/tool output and retry exhaustion follow an explicitly selected adapter/application policy; no inferred zero usage or stacked retries |
| V-M2. Small context and long history | FR-35/38; M2 | Context/history strategy and engine; P0 CONTRACT-004/005 | Configure a small-context local-server profile; retain authoritative history while bounding model input. Pending tool pairs, approvals and unknown outcomes survive any selected redaction/compaction. Qualify the selected bound/overflow policy and source availability; never infer original history from a later model prompt |
| V-M3. Failure-point matrix | FR-14/28/34/42; M3 | Engine and store test kit, slice 9 | Inject failure before intent, after intent/before dispatch, after external effect, during result normalization, before/after commit, and before notification. Cover ordered mixed safe/unsafe batches; log-prefix property tests supplement these execution tests |
| V-M3b. Replay and stochastic task quality | FR-28/38; M3 | Test kit, slices 1/2 and application qualification | Fixed-response replay reproduces runtime decisions and reports request drift. Separately grade fabricated research, extraction and approved-action outcomes across named server/model profiles; report repeated-trial results without treating replay as model-quality evidence |
| V-M4. Dependency boundaries | FR-31/38; NFR-8; M4 | Packaging and adapter owners, slices 0/1 | A clean base install has no provider SDK imports or transitive dependencies; selected optional adapters disclose and qualify their closure. A later optional adapter must qualify its own exact dependency closure before support is claimed; Agent is selected; the release runtime/extra closure is checked under Q0 |
| V-CLIENT. Identity and reconnect | FR-4/17–20; NFR-4/6 | Client/store and telemetry, slices 4/5/6 | Two concurrent actors retain separate credentials, reconnect from persisted positions, and recover authoritative changes while slow readers stay bounded; no prompt, tool-content or credential marker appears in operational telemetry |

**Governing execution boundaries.** CONTRACT-002 and ADR-001/014 specify the session-wide effectful-call barrier, authorized manual resolution, actual worker permit lifetime and local replacement-work refusal. These close H1/H2 at design level; V-H1/V-H2 remain required execution evidence. The application still supplies cross-session business idempotency and downstream fencing. Optional P1 reconcilers do not replace P0 manual resolution or authorize an automatic new effect.

**Sequencing.** Approval enforcement, current authorization and pre-effect intent are required whenever an effectful or replay-unsafe tool is dispatched, including characterization/demo paths. Later slices add production storage and fault qualification; they do not authorize an earlier path to bypass those gates. Context projection/compaction and full model request bounds are P0 under CONTRACT-004; configurable usage/cost thresholds remain application policy. The numeric performance targets remain proposals until measured.

**Evidence closeout.** A qualification run should record the source/artifact versions, selected store capabilities, configured deadlines/context policy, fabricated scenario IDs, model/server profile when applicable, fault point, observed effects and recovery state, verification result, and capture limits. OTel claims additionally need a real receiver/export correlation check under the selected diagnostics practice; console silence and no-op tracers prove no exporter integration. Store operational evidence separately from content-bearing fabricated eval fixtures. No comparative framework benchmark is required; selected optional extras require their own installed closure and behavioral qualification before support is claimed.

## Traceability

The functional mapping above is the release-scope index for all 53 stable FRs; qualification IDs map their design owners to the primary proving work below. Exact interfaces stay in the contracts.

| Requirements | Component / contract | Test strategy |
|---|---|---|
| FR-1 to FR-5, FR-38, FR-49 | Runtime/model integration; CONTRACT-001/002/005 | Q1/Q2 adapter, wire, stream, identity and terminal suites |
| FR-6 to FR-10, FR-26, FR-27, FR-42, FR-44, FR-46, FR-47 | Facade/tool integration; CONTRACT-002 | Q1/Q4/Q5 normalized gates, approval/effects, failure/worker/recovery tests |
| FR-11 to FR-16, FR-34, FR-37, FR-40, FR-41 | Sessions/stores; CONTRACT-003/005 | Q4 durable lifecycle/idempotency/archive/resume tests; fork P2 and auto-resume P1 |
| FR-17 to FR-21, FR-48 | Client/session service; CONTRACT-003 | Q6 owner-scoped pages, atomic snapshot/feed, commands, bounds and benchmark baseline |
| FR-22 to FR-25 | Runtime/telemetry; CONTRACT-002/005 | Q7 metadata-only audit, usage and optional real OTel receiver |
| FR-28 | Public-port/runtime test kit; CONTRACT-001 through CONTRACT-005 | Q0/Q1/Q8 dummies, conformance, fabricated replay and upgrade failures |
| FR-29, FR-30, FR-33 | Reference CLI/TUI; CONTRACT-003 | Q0/Q4/Q6 installed offline/durable/pseudo-terminal journeys |
| FR-31, FR-32, FR-36 | Packaging and contributions; ADR-003/006/007/012 | Q0/Q8 clean base/extras, license texts, contribution and release matrix |
| FR-35, FR-45, FR-50, FR-52, FR-53 | Context/history/model integration; CONTRACT-004/005 | Q2/Q3/Q4/Q6 coverage/codec/readiness/attempt/hash/current-source and restart tests |
| FR-39, FR-43, FR-51 | Optional Gateway profile/history; ADR-013 and CONTRACT-005 | Q9 fabricated live profile evidence (P1) |

### Gaps
- [ ] Feature specifications cover only FEAT-013 to FEAT-017 (FR-65 to FR-70) and user stories only US-001 to US-003 (FR-54 to FR-61) and US-065 to US-069. FEAT-001 to FEAT-012 are not authored; FR-1 to FR-64 are governed by the PRD and CONTRACT-001 to CONTRACT-005.
- [ ] The performance numbers are proposals (NFR-7); the first baseline validates or replaces them.
- [ ] Complete Q0-Q8 for every required release capability/profile; retain explicit subset/version evidence.
- [ ] Complete Q9 before supporting the optional Gateway profile; generic external-readiness behavior remains P0.
- [ ] Execute H1/H2, context, resolution and reconnect qualification against the now-complete contract surfaces in TP-001; design completion is not passing implementation evidence.

## Concern Alignment

- **Concerns used**: `python-uv`, `hexagonal-architecture`, `modularity-and-encapsulation`, `concurrency-model`, `testing`, `o11y-otel`, `resilience`, `security-owasp`, `scope-discipline`, `code-shape-ceilings`.
- **Constraints honored**: the core reads no environment; every port has a dummy and a suite; gates fail closed; telemetry carries no content; ceilings apply globally with no per-file exceptions.
- **ADRs referenced**: ADR-001 to ADR-021; CONTRACT-005 separates content authority and correlation.
- **Departures**: the core does not use pydantic-settings; the named internal runtime integration imports selected pydantic-ai-slim while public payloads/ports stay Tether-owned (ADR-003; both recorded in concerns.md).

## Constraints & Assumptions

- **Constraints**: Python 3.11 floor with an explicitly qualified interpreter matrix; async I/O only; Pydantic/AnyIO and selected pydantic-ai-slim in the base, with new dependencies requiring their governing decision; no credential, private data, or reference to a private repository in the repository, fixtures, or cassettes.
- **Assumptions**: A hosted CI service is available; the first downstream platform may adopt after a library release. Its adoption is not release evidence. The existing Apps deployment is context, not proof that every proposed library contract is implemented.
- **Dependencies**: pydantic-ai-slim is the selected Agent dependency. Release pins and optional provider closures require Q0/Q2/Q8 qualification. AgentKit remains excluded; no default owned loop/client is planned.

## Risks

| Risk | Prob | Impact | Mitigation |
|------|------|--------|------------|
| The ports or the provider surface are too narrow or too wide | M | H | Exercise public consumer-shaped scenarios before slice 10; evaluate concrete downstream mismatches during post-release adoption |
| Per-step commits cost too much latency | M | M | One commit per step with its entries batched; benchmarks in slices 4 and 5 before the budgets are set |
| Local durable startup exceeds the quickstart budget | M | M | Measure/optimize the JSONL reference profile; embedded Postgres is separate and volatility is never a silent fallback |
| A derived archive is mistaken for a complete record | M | H | Capability flags and the pending, denied, unavailable results; the suite checks them (ADR-019) |
| The change feed's resume and coalescing rules are subtle | M | H | Property tests for ordering and resume; consider a bounded model (formal-methods) if tests find surprises |
| A blocking call stalls the event loop | M | H | Offload; `ASYNC` lint rules; a loop-lag test |
| Protocol variations or optional-adapter dependencies break compatibility | M | M | Selected adapter wire/stream and local-server conformance; exact slim/runtime pins and optional closure checks |
| Unverified competitor cells hide a product that already does this | M | H | Validate in `frame` before building past slice 4 |
| Publication blocked by a repository or release decision | L | M | Slices 0 to 9 proceed privately |

## Open Decisions

| Decision | Owner | Blocks |
|----------|-------|--------|
| The performance numbers (proposals in NFR-7) | Erik LaBianca | Slice 4 acceptance, slice 10 |
| Local JSONL history/journal crash and startup qualification | Local provider implementation | Slice 9b |
| Exact Gateway source/tag/receipt mapping and retention configuration | Provider qualification | Slice 9b/11 |
| Native/compatible transport and optional Harness component subset | Model/context integration owner | Q2/Q3 support claims; Agent selection is settled |


Optional archive composition now uses independent source/sink ports and the existing
reference-complete ArchiveBundle. The bounded volatile reference adapter verifies immutable
snapshot identity, projections and closure, with precomputed metadata/content indexes. Current
Client policy guards explicit tiers, live-miss fallback, nested original-content hydration and
opaque tier/query/owner cursor wrappers. Pending/denied/unavailable are explicit; derived pages
remain partial. Application retention invokes the bounded off-turn export→sink helper after
idle/close; no scheduling or eviction policy runs inside Agent. Full restore checks raw payload
and restore authority, isolates actor snapshots at every provider boundary and compares exact
reconstructed identity for retry. It preserves unknown/pending/closed state without execution.
The reference profile keeps original provider/codec addresses; cross-provider remapping is
unqualified. Release evidence distinguishes current local integration from complete-profile
performance, broader faults, telemetry and remaining selected slices.


Slice 5 first adds the version4 pure caller-bound store seam and propagates it across all Client,
owned-job, follower/outcome, archive and lease paths. Owner mismatch, fresh credential identity,
provider mutation isolation and borrowed lifecycle qualify that seam on the local profile before
Postgres. Then add injected async acquisition, explicit SQL migrations and shared namespace root,
paired journal/history adapters, live transaction/fencing/uncertain-commit/restart suites and real
multiprocess tests. Applications retain pool/role/RLS/maintenance choices. Caller failure cannot
fall back to service authority; no copied consumer synchronous service-pool code proves this.


Slice5's first SQL checkpoint implements DatabaseRoot, explicit revision1 plain-SQL migration
and PostgresHistory behind the optional postgres extra. The source borrows idle async connections;
Tether owns transaction completion and retains actual acquisition/commit/release work through
finite caller waits and cancellation. Migrations refuse unmanaged or drifted structures, including
unlogged tables. Ordinary opening verifies schema/revision/checksum, namespace and selected
PostgreSQL18 durability settings. History stores canonical byte envelopes, immutable scoped keys,
ordered failure slots and a shared exchange/source codec; failed-envelope bytes still count toward
aggregate read bounds. Real database cases cover those boundaries and a public Agent approval
journey after reopening independent JSONL journal/Postgres history roots. This is useful without
claiming PostgresSessionStore. Next implement transactional session entries/projections/feed,
leases and fencing, then qualify true multiprocess takeover/stale writes/uncertain acknowledgments,
restart and deployment RLS. Embedded-server convenience and broader Client/testkit/performance
closure remain selected work; pinned development server wheels are test infrastructure only.


The next slice5 checkpoint extracts shared pure projection/lookup/pending/usage transitions,
then adds explicit migration2 while preserving revision1 content and namespace identity. SQL
uses indexed sessions, immutable entries, entry groups, pending/effects, per-attempt usage,
transactional owner heads and retained changes. Canonical envelopes remain authoritative;
indexed metadata is updated in the same transaction. Owner-head/session locks follow one order.
Lease checks use server time after lock acquisition and monotonically increasing generations.
Equal-key retries do not increment entries, usage, owner sequences or changes. Reads enforce
count/byte limits before payload transfer and do not hydrate history. Only a leased TurnLog
loads a bounded full execution snapshot for its synchronous entries property. Current caller
acquisition remains explicit; global recovery requires supplied maintenance authority and a
separate owner-scoped recovery extension can serve deployments without broad startup authority.
Root close retains physical work; cross-process fencing protects journal writes while committed
intent/unknown barriers govern effects. Differential tests compare SQL projections to a fresh
SessionIndex rebuild. Keep incomplete primitives internal until complete-port and real-process
qualification passes; optional live notifications are separate from bounded persisted polling.


The following slice5 checkpoint adds the internal bounded SQL read spine before public lease
exposure. Metadata/snapshot reads hold the owner watermark through pending lookup; cached columns
are compared inside SQL without returning redundant untrusted values. Canonical rows require
nonnegative positions and aware timestamps. Shared query/cursor semantics drive SQL filters and
keysets, with bounded aggregate summary/entry lookahead and indexed group membership checks.
Unresolved-effect pages retain original intent positions. Persisted polling advances across
unrelated owner changes, yields bounded prefixes and explicitly refuses gaps, malformed changes
or oversized first events. These read primitives remain internal; they do not advertise a complete
SessionStore. Next implement leased append/update/recovery, current-caller facades and real-process
fencing/takeover before exposing the selected SQL execution profile.


The internal lease/capture checkpoint uses server-time expiry and generation/holder tokens,
checks the fence after final publication, and renews only an unexpired holder at SQL mutation.
Recovery distinguishes lease jobs from logical execution phases, preserving pending approvals
and unknown effects. Two independent roots/connections exercise takeover and stale operations;
these are not multiprocess qualification. Canonical execution capture is bounded under database
locks; retained pure reconstruction runs after database resources exit and checks current lease
validity before yielding. Shared group and usage reconstruction avoids repeated full scans,
with no measured scale claim. Next compose a poisonable leased TurnLog, caller-bound public
facades and explicit maintenance recovery, then qualify real-process loss and the full SQL
Agent/Client lifecycle before declaring the cross-process store capability.


The public SQL composition checkpoint joins the indexed primitives through caller-bound
PostgresSessionStore, poisonable leased handles and explicit root/owner recovery. Maintenance
acquisition identity remains separate from verified row ownership. Global recovery refuses
candidate/result overflow atomically; bounded capture and live prefixes cannot grow past their
selected limits. Cache staging runs as retained pure work, followed by current lease validation.
Post-commit failures cannot masquerade as rejected appends. Root admission gates share actual
worker tracking without closing sibling roots. Shared metadata patch translation remains in the
existing pure projection owner; no import boundary is widened.

Qualification uses real separate Python processes for exclusivity, expired takeover, stale
append/heartbeat/release and killed-client intent recovery. Actual paired SQL Agent/Client journeys
cover approval after root restart, safe/unsafe intent/result resume, manual resolution, close and
archive/restore without execution. An application-owned unprivileged-role RLS profile demonstrates
owner isolation, live credential refresh and no service fallback after caller refusal. Those
fixtures establish selected correspondence, not arbitrary deployment policy, external exactly-once
effects, server power-cut behavior or performance targets. Next complete embedded convenience and
complete-profile Client/testkit/performance closure, then continue remaining selected slices.


The optional embedded helper will reuse the pinned PostgreSQL18 binaries while owning a small
async subprocess lifecycle. The cached synchronous pgserver.get_server lifecycle is unsuitable:
its same-process consumers share one cached object, PID counting does not express root ownership,
and partial startup cannot be reliably cleaned through its public interface. This decision adds
no agent runner or database pool. The existing SQL adapters and caller-aware source remain the
execution/content boundary.

Select a POSIX, non-root local profile with explicit absolute data and runtime directories and
finite startup/shutdown/poll limits. Do not read environment configuration or use an implicit
runtime directory. An OS lock anchored to the canonical data directory excludes duplicate helper
owners independently of runtime directory choice. Accept new empty directories or a validated
Tether-managed directory; refuse unmanaged data and an already-running/orphan server rather than
adopting or killing it. Preserve database files on close; no deletion API is selected.

Keep initialization, readiness, process handles, root creation and shutdown inside retained
ownership. Report sanitized reasons with subprocess output controlled. Caller cancellation or a
bounded wait cannot detach startup or permit another owner. open_root registers an explicitly
supplied source and actor; migrations remain separate and explicit. Closing seals new roots,
drains registered root I/O and actual workers plus in-flight acquisitions, then requests fast
shutdown and retains ownership until physical process exit. Pools and roles stay application-owned.
The optional extra contains the existing SQL dependency plus qualified server wheels; base and
postgres-only imports remain independent of server code. Unsupported binary platforms refuse.

Qualification must cover cold/warm timing, persistent restart, duplicate/symlink-equivalent data
ownership, unmanaged/orphan refusal, failed/canceled initialization/readiness, retained source I/O
and actual workers at close, no caller-to-service fallback, explicit migration and clean installed
extra isolation. Measurements are evidence rather than unaccepted latency targets.


The next closure checkpoint publishes shared public-port storage testkit entry points, extracting
existing logical cases rather than adding another store or execution mechanism. They use explicitly
injected async fixture factories and only public Tether types/ports. A returned metadata-only report
names executed cases and remaining adapter/profile qualification; a passing subset does not confer
complete conformance. Run the same live cases against Memory, JSONL and PostgreSQL, with immutable
history/pending/effect and archive read/restore cases. Retain backend-specific corruption, unknown
acknowledgment, retained-worker, process fencing and crash suites. No pytest dependency enters base.
Correct the stale read-path wording: get may use bounded indexed pending/source metadata, and
persisted-byte integrity/scope validation remains mandatory. No transcript scan is introduced.
Complete-profile Q4/Q6 and later Q3/stream/history matrices stay open until their own evidence passes;
proposed performance budget acceptance remains P1 while asynchronous/bounded behavior stays P0.


Slice 6 first closes typed physical usage accounting before operational telemetry wiring. Extend
AttemptRecorder.observe under model-port version 2, forward typed native/double observations and
reduce by original physical identity with a shared pure owner. Reuse the adapter's existing bounded
wire usage codec; engine code never parses raw responses. Share totals/completeness with SQL/local
projections, current policy usage and restart reconstruction; keep summary storage shape/revision
unchanged. Preserve per-purpose runtime totals and known/missing subcounts without counting final
logical usage twice. Honor explicitly supplied port objects even when they are falsey.

Then port the inspected metadata-only identity/contextvar/exception-suppression and content-marker
test patterns into neutral tracer/audit ports, no-op defaults and bounded collecting dummies. Do not
port domain fields, synchronous sinks, environment builders, global providers or exporter/browser
services into base. Declare field/type/event registries and finite observational ownership before
engine wiring. Known-commit event identities and acceptance-before-delivery protect existing client
frontiers. Qualify current actors, approval/resume, cancellation/unknown commits, sink/tracer errors,
physical-worker outstanding/exit and privacy markers; ship reusable audit/tracer port checks.
Optional OTel still needs a distinct real receiver proof. Neither checkpoint adds an agent loop.


Slice6 physical-usage prerequisite now has local execution evidence in the release record:
model-port2 observations, shared accepted-fact totals/missingness, actual-purpose policy budgets,
terminal failures and restart reconstruction. The unchanged final gate passes958 cases in30 groups
with 91.99% branch-inclusive coverage and strict typing0. Fresh hash-locked base/OpenAI/postgres/
embedded installs exercise installed Agent usage; SQL profiles also exercise typed receipt totals
and the public logical storage suite. Package sources match the tested tree in both wheel/sdist.
Review corrected optional-count enrichment, terminal-error phantom missingness and legacy null-id
collisions. Custom recorder coverage remains explicitly incomplete; cassette-v1 is no physical-retry
proof. This checkpoint does not complete audit/tracing or broader release/profile qualification.


The next slice6 checkpoint defines telemetry contract1 and public neutral defaults/test doubles,
then reusable logical sink/tracer conformance. Protocols and default no-ops stay in types/ports;
recording doubles and fixture adapters stay in testing. Engine delivery remains a separate bounded
owner: finite copied queue admission, per-delivery/shutdown bounds, retained tasks and failure/drop
counters. Wire accepted-entry metadata only after the trusted acceptance frontier, with explicit
field/type registries. Worker lifecycle observations link captured accepted intent/attempt identity
without claiming a new durable commit after lease closure. No tracing SDK enters core types.


Slice6 neutral telemetry contract1, no-op defaults, bounded recording doubles and public logical
audit/tracer suites now have execution evidence in the release record. The unchanged final gate
passes992 cases in31 groups at92.29% branch-inclusive coverage with strict typing0. Fresh
hash-locked base/OpenAI/postgres/embedded installations run both captured/no-op suites without
pytest; wheel/sdist byte-match all128 tested package Python sources. Review closed malformed
metadata, conditional report, cross-loop capacity and swallowed-exception qualification gaps.
Engine delivery/wiring, failure/content/acceptance/worker proof and real OTel transport remain
separate work. No recording-double result is a real receiver claim.


Engine observer integration first adds bounded delivery and guarded tracing helpers, then accepted
metadata registries and Engine/Governance hooks. Configure pending callback/queue count, packet
bytes, bounded dedup, delivery and shutdown waits explicitly. A delivery timeout retains the single
physical emission slot until actual exit; clean task contexts prevent first-actor trace inheritance.
One caller deadline covers cleanup, while physical/store release proceeds independently of a
stalled observational emission. Barrier tests cover commit-before-callback cancellation, changed
actors in a queued event, cross-thread callback admission, close during emission and worker exit
after canceled waits. Distinguish executor-function exit, returned-awaitable completion and accepted
result. No callback captures Actor/credential/span-manager objects or authorizes new effects.


The delivery helper retains one loop-owned timer while pending callbacks, the runner or actual
emission remain. This explicit strong owner survives asyncio's weak task tracking after bounded
close. The timer carries a clean context, renews at one-second intervals only while work remains,
and is canceled on drain; default disabled delivery starts none. A private-Future/weakref regression
covers dropped caller ownership after both deadlines, then collection after actual exit. Removing
the retention owner makes that regression fail. This helper evidence does not qualify Engine wiring.


Slice6 observer delivery/tracing helpers now have scoped execution evidence:1029 cases in33
bounded groups,92.26% branch-inclusive coverage and strict typing0 pass the unchanged full gate.
Afterward only the lifetime regression was strengthened; all37 helper tests pass with unchanged
package sources. A disabled-retention negative control is detected. Fresh hash-locked base/OpenAI
installs pass observer and prior logical suites, and all131 package sources match wheel/sdist.
Independent read-only review found no remaining helper blocker after strong ownership was added.
Engine/Governance/session wiring, operational content/actor/worker qualification and real OTel
receiver proof remain separate work; no helper result claims those integrations are complete.


The Engine accepted-journal checkpoint composes one observer facade per Engine with its qualified
delivery/tracer helpers. Governance admits copied closed-registry metadata only after exact known
acceptance and shared accounting. Source gate/model context survives the later acceptance boundary;
source proposal turns remain distinct from current lease phases and principal refresh. The fixed
runtime callback scopes an existing model request through bounded validation and response acceptance,
yielding only traceparent; Pydantic AI Agent still owns iteration. Per-call usage has an incremental
shared index, avoiding telemetry transcript rescans or another usage counter.

Session cleanup first seals/drains execution, then releases storage, then seals/drains observations.
Only the caller's finite deadline governs its wait; retained observer cleanup cannot retain a store
root solely for metadata. Next qualification covers actual Agent source/privacy/stable retries,
unknown/rejected commits, approval principal refresh, concurrent actors and stalled sink/root reopen.
Client read/genesis/metadata observations, actual worker/tool/retrieval/context spans and optional
receiver proof remain separate implementation/qualification checkpoints rather than assumed coverage.


Remaining Client semantic audit requires exact mutation receipts rather than inferred snapshots.
Idempotent create may return an existing session's current summary; its last_seq/timestamps or a
preceding find cannot prove genesis. Preserve create/update return APIs and plan an optional typed
actor-bound store companion returning created/existing or accepted-mutation/no-op plus exact
identity from the same authoritative transaction. Forward current caller and root lifetime; no new
pool or storage telemetry callback belongs there. Select and specify the companion in CONTRACT-003
before implementation. Without it, only explicitly named successful-return observations are honest;
they do not complete session_started/session_settings coverage. Qualify concurrent stable-ref
creation, intervening updates, no-op patches, exact concurrent receipts and unknown acknowledgments.

Before optional OTel export qualification, extend the neutral telemetry contract to preserve explicit
optional audit trace_flags alongside paired IDs. Current packets contain IDs only and clean sink
contexts cannot recover real flags. Define strict uint8, None for unavailable legacy context and no
ambient/sampling inference; qualify zero/nonzero flags and invalid/partial negatives. This P1
receiver-readiness work does not block the scoped metadata-only Engine checkpoint.


The Engine accepted-journal checkpoint now passes1041 cases in33 bounded groups at92.31% branch
coverage with strict typing0 and all unchanged gates. Its114 focused checks include actual Agent
restart/resume, current confirmation principal/phase, accepted/unknown commits, content exclusion,
concurrent actors and root reopen while the sink remains active. Review corrected early model-span
finalization and finish-reason fidelity. The first full attempt had an existing native cleanup timeout;
the isolated unchanged case and complete unchanged rerun pass. Fresh four-profile hash-locked
installs exercise Agent audit/trace/usage correlation; SQL profiles retain typed usage/public testkit
proof. All133 package sources match wheel/sdist. This is scoped evidence, not complete Q7,
worker/Client/retrieval/context instrumentation, OTel receiver, hosted-matrix or release qualification.


Worker observation requires actual operation ownership first. Separate bounded physical executor
permits from bounded retained operations (defaults8 and32). Admit a shielded completion proxy
before submission or async task creation; retain it across raw function return and same-loop
awaitable adoption. A cancelled waiter returns promptly while cancellation-resistant child work
keeps the session busy and storage owned. Close preserves one finite caller deadline. Copy the
execution context, and keep completion callbacks and the lifetime retainer in clean contexts.
Bound fresh awaitable chains to16, close unstarted abandoned coroutines and drain existing live
returned children even after depth refusal. Refuse foreign-loop adoption and completed cycles.
Qualify nested mediated reads with physical capacity1, queued cancellation, late failures, failed
submission/task creation/cancellation requests, depth refusal, GC ownership and root reopen.
This correction adds no worker telemetry and does not claim complete Q5 or Q7 qualification.

The operation-ownership correction passes1057 cases in34 bounded groups at92.38% branch
coverage with strict typing0 and unchanged gates. Its120 focused cases include async
cancellation resistance, sync-to-awaitable handoff, one-slot nested reads, late failures,
queued cancellation, creation failure, depth/cycle refusal and root ownership through GC.
A disabled-retainer negative control detects premature task collection. Independent source
review found no remaining blocker after live-descendant draining and cancellation-failure
fixes; reviewer did not rerun tests. Installed-artifact qualification is recorded in the
execution receipt; broader Q5/Q7 remains open.


The next slice6 worker checkpoint instruments selected tool.run dispatch through immutable scalar
identity captured only after known intent acceptance. It preserves original replay intent/source
identity and gives each physical dispatch a new UUID. Distinguish waiter, actual initial function/body
and retained operation completion; late lifecycle packets have no journal/result authority. Enter/exit
span contexts within the actual task/thread, preserve sync offloading and keep default omission free
of descriptor construction, event serialization and observer tasks. Qualify actual Agent safe replay
and read-only dispatch, queued/admission cancellation, late return/raise, returned awaitables,
current approval principal, exact/unknown intent acceptance, copied parent context, tracer/sink failure
and root release while a sink remains active. This checkpoint does not complete nonjournal Client,
retrieval/context instrumentation, real OTel receiver or broader Q5/Q7/release qualification.

The tool/worker lifecycle checkpoint passes1085 cases in34 bounded groups at92.46% branch
coverage with strict typing0 and all unchanged gates. Its28 targeted cases qualify actual
thread/Task parent contexts, safe replay with original intent and distinct dispatch IDs, read-only
Agent dispatch without an intent, current approval principal/phase, unknown/mismatched intent
acknowledgments, queued/pre-entry cancellation, late return/raise, returned awaitables, observer
failures and root release while a sink remains active. Another106 affected Agent/approval,
ownership and recovery cases passed before the final three targeted additions; the full gate
includes all cases. Independent source review found no concrete blocker; reviewer did not rerun
tests. Installed-artifact evidence belongs to the execution receipt. This remains scoped lifecycle
evidence rather than complete Q5/Q7, Client/retrieval/context, OTel or release qualification.


Implement the optional version1 atomic mutation-receipt companion before nonjournal Client audit.
Preserve legacy summary APIs, require exact scope/frontier and bounded copied metadata entries,
and discover only through current actor-bound facades. JSONL captures genesis under its existing
lock and factors the existing fenced append result; MemoryFiles uses the same path. PostgreSQL
reuses its locked create/publish transaction and existing Appended(entries,summary,prefix), without
schema changes, extra acquisitions or transcript reconstruction. Qualify the companion independently
through a public logical suite and adapter fault/credential/concurrency cases. Only then wire Client
audit after known receipts and before later disclosure checks. This prerequisite alone does not
complete nonjournal Client semantic audit.

The atomic mutation-receipt prerequisite passes1132 cases in36 bounded groups at92.55% branch
coverage with strict typing0 and all unchanged gates. Its47 new cases cover local/volatile/SQL
logical suites, stable-ref races, exact frontiers through later lease-release updates, empty/equal
patches, expired-phase recovery without a metadata commit, unknown create/update acknowledgments,
current credentials, foreign owner, bounds, loop/close/copy isolation and two detected conformance
negative controls. Another60 focused receipt/Client metadata/store-suite cases passed before the
final fault/concurrency additions; the full gate includes all cases. Independent source review
corrected shared qualification reporting and found no remaining concrete blocker; reviewer did not
rerun tests. Installed-artifact evidence belongs to the execution receipt. Client nonjournal audit
still requires separate validated receipt mapping and current authorization observations.


Wire the fixed Engine observer facade through SessionService/SessionAccess for direct current
Client authorization and receipt-backed genesis/settings audit. Gate IDs are observational UUIDs,
never journal positions. Select the optional companion only on the current actor-bound facade for
audit-enabled mutations; invoke once, bound/fresh-validate/copy, emit semantic metadata, then retain
existing disclosure awaits and public summary-size checks. Separate receipt-byte bounds from
public response bytes. Legacy capability0 emits explicitly successful-return observations only.
Qualify revoked disclosure after acceptance, same-ref races/dedup, exact per-entry mutation identity,
invalid/unknown/oversized receipts without retries, separate late size failure, concurrent principals,
content exclusion, policy/observer cancellation/failure and root cleanup independent of a hung sink.


The Client observer checkpoint passes1192 cases in38 bounded groups at92.57% branch-inclusive
coverage with strict typing0 and all unchanged gates. Its60 new cases qualify direct current policy,
strict malformed typed-decision refusal, exact receipt mapping, same-ref races/noop/equal patches,
unknown/invalid/over-budget receipts without write retries, later disclosure cancellation/revocation
and public size refusal after known acceptance, concurrent current principal/credential isolation,
metadata-only parent correlation, honest legacy coverage, sink failure and root release while a
sink remains active. Archive owner queries omit session identity; per-item and owner-wide feed gates
use exact known session IDs. Final104 focused Client observer/archive/follow cases pass. Independent
source review corrected strict policy revalidation and correlation gaps, then found no concrete
blocker; reviewer did not rerun tests. Four installed profiles and source/artifact hashes are recorded
in the execution receipt. Retrieval/provider observations remain the next bounded checkpoint.
Context telemetry must accompany the still-missing source-addressed context runtime in slice9a;
provider narrowing alone does not establish C4 context preparation. Optional real OTel receiver,
trace flags, broader Q5/Q7 and release qualification remain separate.


Instrument mediated ToolContext.read and existing provider_hook waits through fixed scalar
observations. Governance returns exact accepted authorization entries; only its known negative
policy decision maps to the promised RetrievalDenied type. Invocation closures preserve original
source attribution while current Governance supplies continuation principal/phase. Fetch remains
application-owned and runs through the existing retained Worker Operation; waiter observations
cannot claim actual fetch exit. Provider namespaces are captured/validated once for observation,
with unknown or mutated IDs omitted/counted and methods closed. Hook return observations precede
existing output validation; no arbitrary extension dictionary becomes an audit payload. Qualify
actual Agent sync/async/returned-awaitable paths, nested reads at worker capacity1, accepted gate
failures, typed denial, current approval/resume identities, cancellation/timeout/late completion,
privacy, namespace negatives and secondary observer failures. This instrumentation does not replace
slice9a's still-missing functional source-addressed context preparation and its separate evidence.


The retrieval/provider observer checkpoint passes1231 cases in39 bounded groups at92.61%
branch-inclusive coverage with strict typing0 and all unchanged gates. Its39 targeted cases qualify
actual Agent mediated reads/hooks through sync/async/returned awaitables, exact accepted gates,
typed denial versus append/fetch failures, nested reads at physical capacity1, approval and fresh
resume identities, retained cancellation/timeout, safe namespaces, opaque values, privacy and
secondary observer failures. The durable shutdown check releases the storage root while an audit
sink remains active. Another104 existing affected Agent/governance/worker cases passed before final
targeted additions. Independent source review found no blocker and corrected resource-hashing
wording; reviewer did not run tests. Four installed profiles and140 matching package sources are
recorded in the execution receipt. Context remains coupled to the missing functional slice9a
pipeline; general governance extension, optional trace flags/real OTel receiver and broader
Q5/Q7/release qualification remain.


Slice9a begins with a pure context foundation checkpoint: strict source-addressed values,
untouched-snapshot provenance alignment, two-stage visible/final filtered coverage validation,
complete-group/protection checks, deterministic source/omission/existing-summary materialization,
Full/Tail planners, bounded copied ScriptedContext/FixedEstimator doubles and public conformance
factories with explicit independent estimator oracles. FixedEstimator is fabricated evidence only.
No model, store, policy or Agent authority is conferred by these helpers. A provided summary text
mapping is already verified content supplied by the future executor, never hydration or proof.

The next checkpoint integrates default FullContext into the existing Agent ModelPort boundary,
keeping the full SDK conversation a verified derivative. Bound initial history hydration as well as
per-request preparation. Apply providers against untouched snapshots with explicit filtered IDs;
retain current READ_SESSION and ModelPort policy gates, full-payload estimation and per-attempt
rechecks. Commit lease-owned preparation ordinals and context_use before egress, refuse unknown
acks until explicit fresh reconstruction, and add metadata-only context observations. Then add
bounded tool-free governed summary calls, shared attempt/usage accounting, current identity/profile
binding, content-before-compaction atomic facts, actual committed summary indices and restart reuse
checks. No fallback loop, permissive provenance matching or synthetic precommit summary index is
allowed. Qualify changed authorization/redaction/config/profile, failed/unknown commits, protected
pending/unknown groups, oversize instructions/schemas/attachments, summary failure/refusal/truncation,
shared deadlines and actual reopen/reconstruction. This foundation alone does not complete C4/Q3.


The context foundation checkpoint passes1315 cases in42 bounded groups at92.60%
branch-inclusive coverage with strict typing0 and unchanged gates. Its84 focused fabricated cases
include an exhaustive small ordered-mapping oracle and independent underestimation/mutation/coverage
negative controls. Independent final source review found no remaining blocker; reviewer ran no tests.
Four fresh installed profiles and148 matching wheel/sdist package sources are
recorded in the execution receipt. An initial unchanged native initialization cleanup timeout and
its5.00-second isolated pass are retained there; no native assertion or deadline changed. This is
pure foundation evidence. Engine preparation, actual wire fit, governed summaries, accepted context
facts, restart and context telemetry remain the next C4/Q3 work.


The next main-request runtime checkpoint integrates FullContext and TailContext into the existing
Agent preparation boundary. It preserves the complete original SDK conversation, carries original
source positions through sequential provider narrowing, refuses protected/partial tool-group loss,
and estimates the complete selected request. Explicit configuration and estimator are required.
Accepted preparation/use records share a logical model-call id and bounded lookup group. Dense
ordinals reconstruct from authoritative journal facts; unknown acknowledgement requires reopen.
Initial hydration and every physical retry admission share the context deadline. Custom recorders
receive the same context rechecks, and final admission follows recorder/policy waits. Current
READ_SESSION is checked again after the last estimator await. Metadata observations follow only
known acceptance; observers remain secondary.

Focused qualification covers real JSONL lost-ack/reopen and approval reconstruction, default/custom
recorder retries through the selected native HTTP adapter, mutation/provenance/protection, explicit
Tail omissions, deadline/retained-worker ownership and metadata privacy. These fixtures do not
establish real token counting. Summary execution/reuse, actual wire-aware estimators and attachment
source/SDK encoding, provisional streaming and the complete C4/Q3 fault/profile matrix remain open.
A summarize proposal currently refuses explicitly; unsupported attachment content cannot reach
ModelPort. No default model-window guess or silent fallback qualifies this checkpoint.


The Full/Tail main-request runtime checkpoint passes1368 cases in43 bounded groups at
92.47% branch-inclusive coverage with strict typing0 and unchanged gates. Its53 new cases
include actual JSONL reopen/unknown acknowledgement, native HTTP retry admission on default/custom
recorders, final admission deadlines and accepted metadata privacy. Independent final source review
found no blocker; reviewer ran no tests. Four fresh hash-locked installed profiles and
154 matching wheel/sdist sources are recorded in the execution receipt. Precise
context refusal assertions replace the former model-error classification without weakening no-egress
checks. Hosted matrix, summaries, actual token estimators, attachments and streaming remain open.


The governed summary checkpoint adds fresh tool-free auxiliary requests and exact accepted-summary
reuse within Agent preparation. ContextServices supplies the existing ModelPort, execution limits,
history and recorder factory; no auxiliary Agent or owned loop is introduced. Shared bounded
response collection limits deltas and terminal payloads. Current policy and caller identity,
physical attempts, usage, final fit and actual callback ownership apply to the auxiliary request.
An explicit generation call id joins compaction to its successful model_call and bounded lookup;
content is stored before their atomic journal batch. Known successful provenance survives a later
preparation failure without a contradictory terminal.

The accepted catalog verifies allocation, generating call, predecessor ancestry and current
post-provider covered-range bytes/refs, scope, spec, strategy and both profile bindings. Reuse reads
current authorized summary content; unavailable originals still stop preparation. Folding uses the
prior summary once and only additional originals in the auxiliary prompt. Generated materialization
uses actual accepted positions while the use record retains the preparation source watermark.
SummarizingContext is opt-in, selects at most one completed block per plan, preserves user messages
by default and leaves final fit to Engine. Attachment-bearing auxiliary inputs refuse explicitly
until a supported source/encoding profile is qualified.

Qualification covers actual Agent generation/reuse and the opt-in built-in, explicit identity modes
and current credential refresh, usage before main authorization, source/config/profile/spec/scope/
redaction invalidation, unavailable/mutating content, predecessor folding, byte/terminal/tool refusal,
retained model work after timeout/cancellation, native HTTP retries on default/custom recorders,
accepted-only compaction metadata, real JSONL reopen at allocation/content/provenance/use uncertainty,
and the selected paired SQL journal/history profile. A history lost-ack regression also exposed and
fixed secondary lease cleanup masking CommitUnknown: the current session store now requires reopen.
Real wire-aware token estimators, attachment encoding, provisional streaming, fidelity/workload
validation, broader external profiles and release/hosted matrix qualification remain open.


The governed summary checkpoint passes1426 cases in45 bounded groups at92.15%
branch-inclusive coverage with strict typing0 and unchanged gates. Its58 new cases include real
JSONL reopen at all summary acceptance frontiers, native default/custom retry admission, paired SQL
usage/reuse and actual retained model work after abandonment. Independent review found two trust/
acceptance hazards, both fixed with exact regressions; final read-only review found no blocker and
ran no tests. Four fresh hash-locked installed profiles and162 matching package
sources are recorded in the execution receipt. Real token counting, attachment encoding, summary
fidelity, provisional streaming and broader external/hosted matrix proof remain open.


The attachment metadata checkpoint extends the selected text/function-tool subset through one
role-preserving canonical JSON text projection. User refs and guarded tool output refs remain in
original history and ModelRequest; SDK text is restored only after complete ordered equality with
currently authorized sources. Marker-looking ordinary text is never parsed for authority.
Successful and failed SDK tool returns share the renderer, including approval continuations and
fresh root reconstruction. The direct one-step Agent helper verifies the same source projection.
Tool output is independently validated/copied before any guard wait; withheld output clears refs,
result hooks may only narrow refs, and changed content or refs are guarded again. Auxiliary summary
inputs carry only authorized post-provider metadata in their bounded source JSON. Artifact fetching,
storage and media transport remain application/profile concerns. Qualify real wire-aware estimators
next; these metadata checks do not establish real token counts, semantic summary fidelity,
provisional streaming, native media or the broader external/hosted matrix.


The attachment metadata checkpoint passes1449 cases in46 bounded groups at92.19%
branch-inclusive coverage with strict typing0 and unchanged gates. Its23 new cases cover actual
Agent restoration/guards/approval, one-way metadata semantics, native HTTP text rendering, governed
summary inputs, real JSONL root reopen and tool-retained ref mutation. Independent review identified
the retained-ref hazard; the fix has an exact regression and final review found no blocker. Reviewer
ran no tests. Four fresh hash-locked installed profiles and163 matching package
sources are recorded in the execution receipt. Real token counting, artifact contents/native media,
summary fidelity, provisional streaming and broader external/hosted matrix proof remain open.


The native estimator checkpoint shares the selected public SDK request composition with a private
in-process capture transport. An explicit hashed local vocabulary/profile builds tiktoken Encoding
without registry, cache, environment configuration or implicit download. Complete native JSON BPE
counts include source/summary metadata, tools and literal settings plus caller-declared framing;
quality stays approximate and ModelLimits remains explicit. Byte roundtrip refuses incomplete regex
coverage. Revision binds the copied profile/tier map, output field, codecs and actual library versions.
Separate active/CPU limits and clean-context executor work retain actual completion and permits through
cancellation. Existing Engine Workers preserves session fencing after the context caller deadline;
standalone calls retain their task lifetime. Constructor compilation has no finite wall-clock claim.
Both context conformance suites now use existing owned Workers so caller deadlines retain callbacks
and factory cleanup. The native physical transport reconstructs only explicit protocol/identity/
correlation headers, refusing ambient SDK header influence at egress. A proven guard-rerun gap is also
closed: provider redactions retain original ToolOutput facts for every later guard pass.

The independent qualification script accepts explicit bounded vocabulary/profile files and compares
actual native wire bytes with a separate Python adjacent-pair BPE oracle. Tests cover fabricated byte
vocabularies and negative controls; selected standard vocabulary evidence is recorded separately.
Remaining work includes provisional streaming/outcome, server-specific framing/token counts, semantic
summary fidelity/workloads and broader Q3/external/release profiles. No second Agent or owned loop.


The native estimator checkpoint passes 1512 cases in 48 bounded groups at 92.19%
branch-inclusive coverage with strict typing 0 and unchanged gates. Its 63 added cases include actual
Agent fit/refusal and summary integration, exact CPU/callback lifetime and current session fencing,
header egress isolation and guard-facts preservation. Independent review found and closed an oracle
whole-fragment edge case; final review found no concrete blocker and ran no tests. Ten explicit
standard-vocabulary native-wire cases agree with the separate BPE oracle. Four fresh hash-locked
installed profiles and 166 matching package sources are recorded in the execution
receipt. Approximate JSON counts with fabricated framing do not establish server accounting, semantic
summary fidelity, provisional streaming or broader external/hosted matrix proof.


The next slice 9a checkpoint corrects incomplete terminal outcomes before provisional delivery.
Structurally valid bounded length/filtered/unknown replies retain text and usage with explicit
incomplete facts; executable proposals are excluded from source messages/manifests. A private runtime
stop is accepted only against the Run's current known journal acceptance, inside the shared failure
and cancellation scope. Unknown acknowledgments propagate, current read authorization still gates
result disclosure, and native missing finish reasons stay unknown over SDK defaults. Client live and
reopened result reconstruction and closed audit metadata use the same semantics. Provisional attempt
binding, delta/terminal consistency, resets, bounded follower admission/loss and native streaming
qualification remain separate work.

The selected native profile additionally qualifies missing, empty and future terminal reasons with
and without valid returned calls. A bounded recorded unknown response rejected by the public SDK
may survive unchanged as incomplete evidence after local error propagation. This fallback has no
SDK projection-parity claim; successful normalization still requires exact text/call comparison.
Original observed reasons, usage, receipts and a single physical attempt remain visible in authorized
exchange evidence. Structural/byte/observation failures cannot enter the fallback.


The incomplete-outcome checkpoint passes 1558 cases in 49 bounded groups at 92.25%
branch-inclusive coverage with strict typing 0 and unchanged gates. Its 46 added cases cover actual
Agent/native terminal handling, original text/usage after root reopen, failed/unknown commits, forged
signals, cancellation during disclosure, public Client retained/reopened current-authorized results
and exact content-free audit statuses. Independent review findings have exact regressions; final
review found no remaining concrete blocker and ran no tests. Four fresh hash-locked installed
profiles and 166 matching package sources pass cumulative qualification. This
checkpoint does not qualify provisional delivery, native incremental streaming, summary fidelity or
the broader external/hosted matrix.


The next slice 9a checkpoint established model-port version 3 stream frames before live delivery:
optional claimed physical identity, copied/validated frames, exact nonempty-delta/terminal text,
consistent attempt state, cancellation-responsive incremental UTF-8 accounting, and corrected
scripted/recording/replay boundaries. Native whole-text frames use the successful transport's
explicit identity. This foundation did not prove a recorder start or disclose live text; the following
Engine/SessionService and native producer checkpoints are recorded below.


The model-port v3 frame checkpoint passes 1605 cases in 51 bounded groups at 92.26%
branch-inclusive coverage with strict typing 0 and unchanged gates. Its 47 added cases qualify strict
frame copies, immutable scoped claims, text consistency/bounds/cancellation, exact scripted and replay
boundaries and native successful retry identity. Independent review findings have exact regressions;
final review found no remaining concrete blocker and ran no tests. Four fresh hash-locked installed
profiles and 167 matching package sources repeat cumulative evidence. Successful start proof,
current-policy live disclosure, bounded broker/reset/loss/reconnect/terminal ordering, and native
incremental streaming were still open at this checkpoint; their later exact-source qualification is
recorded below.

### Native incremental live-delivery integration (2026-10-25)

The frame baseline from merged PR #37 now feeds a recorder-backed accepted-start gate, current-policy
per-delta disclosure, bounded SessionService queues with reset/loss/reconnect/terminal ordering, and
native Pydantic AI incremental SSE production. The native path validates bounded SSE frames before
SDK projection, binds deltas to the successful physical attempt, preserves retry-before-output,
cancellation, usage and terminal evidence, and records the actual HTTP response status. The integrated
source chain and scope for each commit are in the [execution receipt](../evidence/native-stream-execution-20261025.json).

Exact local-source verification passes at `91acbace016b6d44c29a0f7e026eab0f06b68595`:
`make check CHECK_BASE=HEAD` collected 1,620 cases in 51 bounded groups and passed at 91% branch-inclusive
coverage with Ruff, formatting, Pyright (zero errors), layer boundaries and dependency checks. A fresh
wheel and source archive at version `0.0.0.post89.dev0+91acbac` passed the installed base and optional
OpenAI distribution checks. Their SHA-256 values and smoke scopes are recorded in the receipt.

This evidence qualifies the local macOS/Python 3.11.17 source and the installed base/OpenAI package
profiles. It does not establish the hosted Ubuntu/macOS or Python 3.13 matrix, and the installed smoke
does not independently exercise native incremental streaming. No stable release tag or package
publication is recorded; the source remains a local candidate pending the existing publication
authority and hosted matrix result.
