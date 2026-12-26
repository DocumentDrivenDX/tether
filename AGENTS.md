# AGENTS.md

**Canonical guidance for coding agents working in this repository.** [`CLAUDE.md`](CLAUDE.md)
points here and carries no rules of its own.

## What this repository is

**tether** is an open-source Python library for building agent harnesses: Pydantic AI Agent with a Tether invariant integration,
a typed tool-call interface, durable session management, telemetry, and a fast in-process
API that exposes the session list and session data to a user interface. It also ships a simple
CLI and terminal UI as reference clients. It is dual licensed MIT OR Apache-2.0, copyright
FocusedDiversity LLC.

The repository is governed by HELIX. `.helix.yml` scopes the `helix` flow to `docs/helix/`.
Project artifacts (vision, PRD, concerns, ADRs, contracts) govern; the research under
`docs/helix/00-discover/` informs and never overrides them.

## Handling

This repository is built to be public. Hard floors:

- **No credentials, tokens, keys, or connection strings**, anywhere, ever. Build a
  credential-shaped value from parts at runtime if a test needs one; never write a literal.
- **No private or customer data, and no reference to any private repository, client, or
  organization.** Examples, fixtures, and recorded model conversations use fabricated data
  only. Recording a conversation is allowed only on fabricated prompts.
- **Clean history.** This repository's history starts here. Do not import history, files, or
  documents by copy from another repository without reading and scrubbing them first.

## Comment and suppression contract

- Comments only for URL-backed external quirks, Rust `// SAFETY:` invariants, non-obvious
  `@covers`/`ADR`/`CONTRACT`/`TD` references, public API docs for externally consumed libraries,
  license headers, and build directives; every suppression carries a reason.
- No history, bead IDs, review findings, dividers, commented-out code, or unlinked TODOs.

## Working in this repository

- Follow the HELIX activation discipline: read `.helix.yml` and bind the catalog before any
  write under `docs/helix/`; author artifacts from the catalog's template, prompt, and meta
  files, never from memory. Preserve frontmatter except the fields you change deliberately.
- Artifact identifiers are this repository's own (`ADR-001`, `CONTRACT-001`, ...). They never
  link to another repository's identifiers.
- Voice: lead with the finding; never invent numbers, name the owner who can supply a missing
  one; US spelling.
- Stack decisions live in `docs/helix/01-frame/concerns.md` and the ADRs. Do not add a
  framework, runtime, or dependency that no selected concern or ADR covers.
- Public I/O operations are asynchronous (ADR-001). Pure planners/factories may be synchronous.
  Do not add a blocking I/O facade or `run_sync` helper, block an `async def`, or use `time.sleep` in a test.
- The core package reads no environment variable. A settings object is built at the composition
  root and passed in. The boundary checker enforces this for every `tether` module, including
  `tether.cli` and `tether.tui`.
- Every port has a dummy implementation and a conformance suite. A new port needs both.
- Port before you write. When the first downstream platform already has a tested implementation of a component, port it: read it, remove what is specific to that platform, adapt it to this library's contracts, and bring its tests. Do not reinvent it. The commit that adds ported work names it by description, never by the private repository's name.
- Use Pydantic AI Agent as the single runner (ADR-003), with `pydantic-ai-slim` in the base.
  Do not implement an owned loop, default HTTPX protocol client, or private graph integration.
- `tether.runtime.pydantic_ai` owns Agent/capability/message/Conversation integration;
  `tether.adapters.pydantic_ai` owns selected provider clients. Core public types remain Tether-owned.
- Foundation-model SDKs stay out of the base dependency closure. Explicit optional adapter extras
  may use them under ADR-002/012 after profile qualification. SDK wrapping alone is not lock-in.
- Tether owns current policy and READ_SESSION checks, approval/invocation bindings, intent/result
  commits, unknown effects and recovery. Journal facts and original history are authoritative;
  SDK conversation/context/checkpoints are verified derivatives. Fixed trusted capabilities cannot
  add a dispatch or model-call bypass. SPIKE-004 is bounded evidence, not production conformance.
- Telemetry and audit entries carry identifiers, sizes, and reasons, never message or tool
  content.
- When qualifying a user scenario, capture real screenshots or a short video with fabricated
  data for the microsite. Follow `docs/microsite.md`; keep reproducible capture recipes and
  versioned evidence, and publish only journeys whose assertions passed.
- Add regression coverage for changed behavior. Do not lower checks, weaken assertions, or add
  a skip or an ignore to get a change past a gate.
- Commit only when asked. Agent commits and pull requests use roles only: no person names or
  logins, and no client or organization names. A `Co-authored-by:` trailer may name the coding
  agent, never the person directing the session. Crediting an outside contributor under ADR-007
  is unchanged.

## Checks

Use Python 3.11 or the explicitly qualified release matrix, through uv rather than system Python.
Run `uv sync --locked`, then `make check`. CI and the committed pre-commit hook use the same
recipe. `make hooks` installs the repository-local hook path when you want it enabled.

Keep `uv.lock` current. `make check` runs lint/format, strict source typing, shape ceilings,
architectural import checks, the reachable base dependency audit and negative-control tests.
The suite is collected through pytest's public API and every node runs in bounded groups
(maximum 32 cases/64 KiB of ids per child). Each child has an explicit configurable 1,800-second
emergency watchdog (or an explicitly externally supervised mode); this contains hangs and is not
a functional speed requirement. Watchdog exhaustion, interrupted execution, or unresolved cleanup
is incomplete evidence and a nonzero result. Branch coverage accumulates across collection/groups
and the unchanged 85% global floor is enforced once at the end. The inventory remains exhaustive:
empty/duplicate inventories, skipped required cases, and any failed stage refuse success. Do not
filter cases or lower coverage to fit one whole-suite process deadline.

Full checks run up to half the available CPUs (maximum 16 concurrent groups, minimum one).
Each child owns its pytest temporary root and coverage file. The gate combines those files with
collection coverage and joins results in original order. When deliberately adding or renaming
cases, run `make test-inventory` and review the diff of `scripts/test-inventory.txt` before
committing. Investigate missing cases. Both PR and full checks compare the sorted IDs.
`make web-check` includes the full Python
recipe and builds the UI before testing. Use `scripts/verify-full.sh` for PR evidence.

Slices 2–3 add the gated `tether.engine.Engine` facade, pinned tool registry, normalized
argument/approval bindings, source verification, intent/result commits and fixed serial Agent
tools, followed by local JSONL journal/history, atomic projections, ownership/fencing and
journal-derived pending approval reconstruction. `MemoryTurnLog` and `MessageHistory` remain
limited volatile test subsets; full durable ports live in `types.storage` and `types.history`.
Local storage requires explicit `JsonlRoot` lifetime and a qualified POSIX single-writer
filesystem profile. Unknown writes poison the open writer until reopen; a canceled close must
retain its OS lock until actual I/O exits. Process-exit tests do not establish power-cut proof.
Supply the original pinned specs when reconstructing pending work; SDK caches confer no
authority. The partial `Tether.client(actor)` facade provides bounded owner/policy-checked
metadata, history, attempt detail and verified pending reads. Raw exchange payloads require
current READ_CALL_PAYLOAD at aggregate disclosure as well as individual hydration. Recovery
currently accepts immediate writable history with all record kinds and durability at least
that of the journal; external/eventual profiles require separate qualification. An incomplete async
context close retains storage ownership and keeps other writers in the same process out until
actual worker exit. On a shared PostgreSQL store another process can take the session over, and
its new effectful calls stay blocked while an earlier effect is unresolved. Persisted follow uses bounded independent replay workers and per-variant current authorization;
retention gaps reset beyond a captured owner watermark. Client send/cancel now use bounded
owned tasks, shielded completion waits, canonical request retries with a lease-protected recheck,
current-source result materialization and supervised lease heartbeats. Finish in-flight heartbeats
before lease release; cleanup retains ownership even after bounded/canceled shutdown. Explicit
command/session/default spec ids must resolve to a supplied unambiguous pinned spec. Confirmation uses authoritative pending facts before cached runners, atomically commits the decision
and running projection before fallible continuation, and refreshes current principal/credential.
Optional approval notes use bounded immutable history outside executable inputs and audit facts.
Retained successful handles follow accepted continuations; late answers cannot repeat effects.
Create/update use bounded copied owner-authorized requests; the store serializes updates.
Omitted title preserves it, explicit None clears it; public settings refuse managed held context.
Close is owner/read-authorized and lease-serialized; it refuses actual workers and unresolved
effects, prepares incomplete-group results before atomic closure, and keeps closed sessions readable.
Explicit cancellation is idle/nonresumable under ADR-010; interruption remains distinct.
Manual resolve requires current RESOLVE_EFFECT and a lease, refuses live workers and conflicting
decisions, and commits unknown-result closure/decision/barrier atomically without new execution.
Reused partial-group refs need scope/profile/call correlation; malformed immutable groups refuse.
Volatile MemoryHistory refs carry and verify owner/session/message scope.
Pure plan_resume uses scoped dense journal facts and immutable digest/replay declarations;
no schema hook, content hydration or dispatch runs inside the planner. Session identity comes
from the leased log. Canceled/superseded ancestry and malformed source identity refuse planning.
Explicit Client/Engine resume now uses public Agent deferred results, current READ_SESSION/RESUME,
scoped original sources, bounded resume ancestry, same-intent safe retries and cumulative model budgets.
Pending approvals move to the accepted phase without approval; changed bindings close invalid.
Invocation intents/results retain original proposal attribution; recovery attempts use the new phase.
TurnLog, SessionStore and JournalFiles share a concrete WorkerLifetime per storage namespace.
All sync offloads, including pending inspection/reconstruction, retain executor futures until actual
exit; lease acquisition in the same process refuses outstanding workers across Engine replacement.
Shutdown seals new submissions and keeps root ownership until physical completion; another process
on a shared PostgreSQL store does not see these workers. Independent local roots do not couple.
SessionStore contract4 requires explicit for_actor scopes for every caller operation, including
retained outcomes, followers, archive transfers and turn acquisition. Owner predicates remain actor.id;
model principal is never the storage owner. Bind a fresh isolated actor copy per callback while retaining
the live Credential object. Borrowed scopes cannot perform global recovery or close root/pool ownership;
factory, I/O, rebind and close enforce the owning event loop before mutation. Acquisition refusal never
falls back to an unbound or broader-role connection. Postgres acquisition/pool/role/RLS/maintenance
composition remains application-owned and requires separate database qualification.
Optional ArchiveSource/ArchiveSink now compose independently. InMemoryArchive is bounded and volatile,
verifies full bundle closure/projections, preserves caller scope and rejects stale/conflicting snapshots.
Client archive tiers/history use present policy, explicit pending/denied/unavailable failures, opaque
owner/query/tier cursors and final aggregate payload checks. Derived history keeps partial status even
on empty pages. Full restore requires raw-payload authority, isolated actor copies at provider writes,
original address/codec compatibility and exact reconstructed identity on retry. It never dispatches,
approves or reopens closure. Explicit Tether.archive_session runs after idle/close outside Agent turns;
application retention scheduling and eviction remain external. No automatic archive_on driver exists.
Provisional stream production and broader process/storage/context/telemetry qualification remain work. `AllowAll` is the documented permissive default. Engine's
default journal attempt recorder checks current reads/model policy and commits preparation
before each physical model attempt; supplying a test recorder does not establish durability.
The new-input seam adopts the lease turn id, prepares content before atomic supersession/start/
input acceptance, and notifies only after the known commit. Result content uses invocation plus
payload-digest keys; the journal retains one result key. Orphan content is never outcome proof.
Accepted supersession invalidates derived Run caches before fallible SDK setup.
Development dependencies include the optional
provider SDK for tests; it must stay out of the runtime base closure. Do not promote fabricated
transport checks to live server/profile qualification.


Postgres slice5 now has an optional `psycopg` acquisition boundary, explicit fresh-schema SQL
migrations and immutable `PostgresHistory`, composing independently with the JSONL journal.
Only PostgreSQL18 logged ordinary tables with fsync/full_page_writes/synchronous_commit enabled
are selected by this checkpoint. Verify schema columns/primary keys/persistence, revision/checksum
and namespace on acquisition. Never stamp unmanaged tables or implicitly repair drift. Preserve
canonical bytes and charge failed-envelope bytes against aggregate reads. Public I/O uses finite
caller waits with actual acquisition/transaction/source-release tasks retained through cancellation;
post-commit release failures are unknown. Closing a root seals only its admission, never an external
pool or sibling root. Old repeated close cannot remove a replacement namespace registry entry.
PostgresSessionStore now composes the selected revision2 SQL profile. Its dedicated process and
Agent suites qualify that profile; do not infer guarantees for arbitrary roles, downstream physical
effects or OS power loss. Embedded convenience and broader release/profile coverage remain work.


Revision2 now adds internal indexed session/journal/projection/feed primitives and shared pure
metadata/lookup/ledger/usage reducers. Explicit migrate upgrades verified revision1 while preserving
namespace/history identity; ordinary opening refuses old revisions. Equal journal keys retain original
positions and owner sequences. Every accepted batch, including existing-key retries, must obey total
byte limits; stored envelopes must remain canonical. SQL projection/ledger/usage/feed changes share
the fact transaction. Pending insertion order and exact restore identity match reconstruction. These
internal primitives do not qualify public session-store leases, takeover or deployment RLS.


Internal SQL metadata, snapshot, entry/group, effect and persisted-feed reads now use bounded indexes.
Keep canonical summary/projection/entry checks and aware timestamps/nonnegative positions. Compare
redundant cached columns in SQL without transferring them. Pending metadata requires original
requested state, position, invocation, binding owner/session and source-reference scope. Preserve
opaque provider/codec metadata until later history hydration. Owner-head shared locks hold the
snapshot watermark through pending lookup. Feed filtering advances across unrelated owner changes;
retention/sequence gaps and oversized first events fail explicitly. No public SQL lease or complete
SessionStore capability follows from those read primitives.


Internal SQL lease/capture primitives use server time after row locks and again after final
publication. Renewals atomically require an unexpired matching holder/generation and derive expiry
from database time. Lease holder identity is distinct from the authoritative logical phase;
recovery ends that phase without clearing pending approvals or unknown effects. Expired current
cleanup is metadata-only; stale cleanup cannot touch a replacement. Bounded canonical capture
releases database resources before retained executor reconstruction and validates the lease again
before returning. Reconstruction uses linear group/usage updates and staged clones isolate groups.
These primitives alone do not confer public capabilities; use the full SessionStore process,
Agent and caller-acquisition qualification below when assessing the selected profile.


Public PostgresSessionStore requires explicit caller facades; root caller I/O refuses. Global
recovery retains the original supplied maintenance actor/credential while row ownership comes
from verified candidates. Bound recover_owner is optional and cannot widen to global authority.
Recovery candidate count is bounded by page_limit, transfer stops at its first byte-overflow
sentinel, and returned recovery bytes are bounded; any failure rolls back the whole operation.
Root-local WorkerLifetime admission gates share the namespace's concrete active-worker registry.
Close seals only that root's submissions; already-running futures remain tracked across roots.
Preflight preparation admission before executor submission, so failed registration cannot orphan
work. Leased handles enforce cumulative row plus final-frame bounds in the append transaction,
including lease-holder bytes; stable keys consume no extra prefix budget. Post-commit staging
and final heartbeat failures poison the old handle as CommitUnknown, except terminal LeaseLost.
A turn handle's append renews its lease in the append transaction; that conditional update is the
last fence. Cache publication follows retained executor staging; staging that outlasts the renewed
window needs a fresh server lease check. Metadata-only
release never clears actual worker ownership; cleanup preserves an existing primary exception.


Optional EmbeddedPostgres owns only the selected binary subprocess and canonical data-directory
lock. Keep its marker inside PGDATA; refuse unmanaged/partial/orphan servers without adoption,
repair or PID-based termination. Explicit config supplies persistent/runtime paths, bootstrap user
and finite waits. TCP is disabled; Unix socket trust lives inside the owned private runtime folder.
No pool, role selection, implicit migration or data-deletion API belongs here. Root openings race
shutdown safely: register, seal and refuse publication. Retain canceled initdb through normal actual
completion, plus unreturned acquisitions and physical workers, before native shutdown and lock
release. Runtime cleanup errors after process exit still release the data lock. Base/postgres-only
profiles must remain independent of server binaries and the cached pgserver Python lifecycle.


Model-port version2 adds typed per-physical-attempt usage to AttemptRecorder.observe. Preserve
known zero, optional subcount enrichment and missingness; never add final logical usage twice.
Only known accepted receipt facts update live policy accounting. Current policy sees committed
retry costs before the next egress. Local/SQL summaries and restart reconstruction share the pure
attempt-keyed reducer; summary storage shape/revision stays unchanged. Custom test recorders retain
logical totals but explicitly leave physical coverage incomplete. Cassette-v1 final responses do
not qualify physical retry-observation equivalence. Metadata-only audit/tracing remains slice6 work.


Telemetry contract1 now has neutral types/ports, no-op defaults and bounded testing doubles/suites.
Tracer context operations remain pure/nonblocking; no SDK objects or invented no-op ids enter core.
Reports list actual conditional checks; fabricated trace ids are not receiver proof. Collecting
records have explicit capacity/byte bounds and copied snapshots across caller loops. Engine
operational wiring, bounded delivery, failure/content and physical-worker qualification remain
slice6 work; preserve the trusted acceptance frontier and actual worker/storage ownership.


Engine telemetry now mirrors only validated accepted journal facts through a closed metadata
registry and one bounded observer owner. Preserve source proposal versus current lease phase and
principal, source-captured gate/model context, and shared per-call retry usage/missingness. The fixed
runtime model observation scope yields only traceparent and ends after response acceptance; it adds
no request/result authority or agent loop. Session close drains physical execution and releases
storage before observer drain. Keep observer failures secondary and all dispatch tasks in clean
contexts. Client nonjournal/genesis/settings observations, actual worker/tool/retrieval/context
instrumentation and optional OTel receiver remain separate work. Idempotent create/update summaries
are not exact mutation receipts; never infer genesis or append audit facts during reads.

Actual execution ownership includes async hooks and same-loop awaitables returned by sync hooks.
Keep physical executor permits separate from retained-operation admission (ExecutionLimits
max_workers and max_worker_operations). Admit the shielded completion proxy before execution;
cancelled callers never release actual child ownership. Drain returned live children even after
depth rejection, close abandoned unstarted coroutines and preserve primary cancellation. The
clean-context WorkerLifetime timer retains weak task cycles until actual completion; do not
remove it merely because the caller and Workers object have become unreachable. No arbitrary
detached-work discovery or foreign-loop adoption is promised. Worker telemetry remains separate.

Worker observations are non-authoritative: capture scalar source/phase/invocation/attempt identity
only after required intent acceptance. Safe replay retains its original intent position and gets
a new dispatch UUID; safe read-only calls have no invented intent. Distinguish logical tool wait,
actual initial function/body exit and owned operation completion. Enter/exit body spans inside the
actual thread/Task; queued/pre-entry cancellation has no body entry/exit. Late callbacks use copied
IDs and closed scalar outcomes only, never Actor/credential/args/result/exception/span-manager
objects, and never commit tool results. Sealed observer drops do not change actual worker/root
ownership. Nonjournal Client audit and retrieval/context/OTel qualification remain separate work.

Optional atomic metadata receipts live in types.mutations (companion version1); discover them on
current actor-bound facades using StoreCapabilities.mutation_receipts, never through a raw-root
fallback. Preserve create/update summary APIs. Created/existing and accepted/noop distinguish
actual mutation from idempotent returns; exact owner/session/sequence and copied metadata entries
come from the same accepted commit before lease release. Noop excludes metadata entries and may
still include expired-phase housekeeping. No schema/pool/transcript scan or storage observer callback
belongs in this seam. Receipts contain content; future Client audit must validate/copy/bound results
and map registered metadata only. The public logical suite and live suite share external credential,
bounds, concurrency and unknown-ack requirements. MemorySessionStore is the volatile dummy profile.


Client receipt-backed genesis/settings and direct authorization observations now share the fixed
Engine observer owner. Validate/bound copied receipts before metadata admission; later disclosure
failure cannot erase known acceptance. Capability0 return observations are explicitly incomplete.
Mediated retrieval and provider-hook instrumentation retains actual Worker Operation ownership;
returned/raised/cancelled observations describe waits, never effect proof or output validation.
Only known committed policy denial becomes RetrievalDenied. Provider observation namespaces are
pinned/validated; unknown or mutated IDs are omitted with a secondary counter. Never forward raw
provider dictionaries or unknown x.* facts into audit. Source-addressed main-request context preparation now supplies accepted metadata observations;
summary fidelity and full slice9a qualification remain work.


Context foundation helpers live in tether.context and tether.types.context (CONTRACT-004).
They provide strict copied source plans, complete-group/protected coverage, provider provenance,
fixed omission markers, Full/Tail planners and fabricated bounded doubles/conformance fixtures.
They confer no authority; Engine now integrates main-request Full/Tail preparation. One committed
READ_SESSION gate covers one load of stored messages and records its count and journal range; never
carry it to another load. Keep untouched
original source snapshots and require unique ordered provenance for fresh provider objects. Provider omissions are
engine-owned IDs without pre-redaction content; validate visible plans before merged final coverage.
Engine commits lease-owned preparation/context-use facts, reconstructs dense ordinals on restart,
and mirrors accepted context metadata. Initial hydration and retry admission share a finite deadline;
custom attempt recorders cannot bypass context rechecks. Governed tool-free summary execution and
accepted-summary reuse now share ModelPort, policy,
physical attempts, usage and the preparation deadline. Compaction facts bind the generating call;
content precedes atomic provenance and actual indices precede materialization. Preserve unknown
history acknowledgement through cleanup, frozen pre-write hashes and known successful terminals.
The opt-in SummarizingContext preserves user messages by default. Attachment refs use the shared
metadata-only text codec; original refs remain authoritative, complete ordered SDK projection must
verify before restoration, and tool output is copied before awaited guards. Withheld output clears
refs; result hooks may only remove them. Summary source JSON carries metadata, never loaded artifact
bytes. Artifact fetching and native media transport require explicit separate profiles. Actual wire
estimation now has an optional native-JSON BPE profile: explicit verified local vocabulary and framing,
no registry/download/credential/physical-attempt use, copied tier/codec/library bindings and approximate
quality only. Count admission is bounded; clean-context offloads retain raw executor completion and
session fencing through cancellation. Constructor compilation is explicit synchronous setup, outside
the Engine deadline. Public context suites retain abandoned callback/factory ownership through existing
Workers. Native egress rebuilds explicit headers; ambient SDK defaults cannot reach physical egress.
Server framing/count fidelity and provisional stream integration remain qualification work. Explicit context
configuration and an estimator are required; fabricated_context is a fabricated test composition only.
Never treat fixed-token fixture conformance as wire evidence.

Structurally valid incomplete model terminals preserve bounded original text and observed usage with
explicit incomplete journal facts, without executable call manifests or SDK success conversion.
Runtime stop signals confer no authority before known current-call acceptance. Client retained/reopened
results hydrate that text only under current authorization and existing byte/entry limits. Native
missing finish reasons remain unknown even if SDK defaults suggest stop. Preserve shared cancellation
and unknown-acknowledgment handling; metadata-only audits retain exact closed incomplete statuses.

Model-port version 3 frames are strict copied values. Nonempty text must concatenate to terminal
content and keep one identity state; supplied identity is only a scoped claim until Engine verifies
a successful start. Snapshot request/identity scalars independently of mutable ports or consumers.
Runtime uses explicit text byte caps with cancellation-responsive incremental UTF-8 accounting.
Scripted explicit fragments emit once; replay regenerates physical identities and refuses inconsistent
successful cassette text at load without changing cassette-v1 matching. The selected native adapter
only streams and binds each text delta to its explicit successful transport attempt.
Do not infer current-policy live disclosure or broker support from frame conformance.
