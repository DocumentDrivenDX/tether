---
ddx:
  id: improvement-backlog
  type: improvement-backlog
  activity: iterate
  status: draft
  updated: 2026-12-25
  authoring:
    home: repo
  links:
    - id: prd
      kind: informed_by
    - id: SD-001
      kind: informed_by
    - id: CONTRACT-002
      kind: informed_by
    - id: CONTRACT-005
      kind: informed_by
    - id: CONTRACT-006
      kind: informed_by
    - id: test-plan
      kind: informed_by
---

# Improvement Backlog

**Iteration**: post-0.4.2 alignment (main at 67ab17a, 2026-12-24)
**Source Learnings**: HELIX `align` pass of the governing artifacts (vision, PRD, FEAT-013..017,
US-001..003 and US-065..069, ADR-001..022, CONTRACT-001..007, SD-001..003, TD-001..003 and
TD-065..069, test plans, deployment docs) against `src/`, `packages/`, `apps/`, `tests/`, CI
runs, `uv audit`, `npm audit`, tags and releases. No open pull requests or issues existed when
the pass ran.

## Alignment Summary

1. The code holds the architecture. The base closure is SDK-free, nothing under `src/` reads
   the environment, the boundary checker enforces SDK, private-module and layer rules, and lint,
   format and the test inventory (4,102 cases) are clean. No requirement is contradicted by code.
2. Specs trail the code in two contracts. The CONTRACT-002 Engine surface (`run_turn` signature,
   `EventSink`, `ScopeBinder`/`SpecResolver`, `SessionState` fields, `Interaction` drivers) and
   several CONTRACT-002/003/007 error and type names describe an earlier design than the one shipped.
3. Specified but untested or unbuilt: the CONTRACT-002 §12 and CONTRACT-005 conformance suites
   for Policy, Provider, ResultGuard and HistoryProvider are absent; Provider, ResultGuard and
   Interaction lack the dummy that AGENTS.md requires of every port. Several CONTRACT-006 HTTP
   error mappings and two asserted rules (no environment reads, no blocking I/O) have no test.
4. Broken or stale: `opentelemetry-api` 1.45.1 carries GHSA-mf5v-w3w3-f6cg (fixed in 1.45.2);
   the changelog, install docs and two package READMEs predate the 0.4.2 release; the test plan,
   SD-001 and SD-002 still describe a pre-0.2 state; `pydantic-ai-slim` is capped below 2.63 while
   2.84 is current.
5. Stack decisions hold: the `web-ui` wheel serves compiled assets and calls no Node at runtime,
   so a Python-only host runs every Python distribution. No reference to the shared Rust core
   exists here, and none is needed.

## Alignment Findings

Classifications follow the `align` contract. Evidence is `file:line` on main at 67ab17a.

### Code behind the specs (INCOMPLETE)

| ID | Finding | Evidence |
|----|---------|----------|
| F-01 | `policy_suite`, `provider_suite`, `guard_suite`, `resume_planner_suite`, `approval_suite` and `context_executor_suite` are specified but absent. `tether.testing.conformance` exports only the archive, context, estimator, live store, mutation receipt, audit and tracer suites. | CONTRACT-002 line 413; `src/tether/testing/conformance/__init__.py` |
| F-02 | `history_provider_suite`, `correlation_suite`, `gateway_history_suite` and the `InMemoryHistory`/`ScriptedHistory` dummies are absent. `MemoryHistory` is the closest dummy. | CONTRACT-005 line 262; `src/tether/testing/execution.py:44` |
| F-03 | Provider, ResultGuard and Interaction have no dummy. Policy has `AllowAll` and no suite. | AGENTS.md port rule; `src/tether/engine/governance.py:46` |
| F-04 | `context_window_exceeded` is a named ModelPort error that no adapter maps and no test exercises. | CONTRACT-001 §Errors; no hit under `src/` or `tests/` |
| F-05 | FR-7 requires that a client can list a session's tools; `ClientProtocol` has no such method. | PRD FR-7; `src/tether/client/protocol.py:36-135` |

### Specs behind the code (DIVERGENT, UNDERSPECIFIED)

| ID | Finding | Evidence |
|----|---------|----------|
| F-06 | CONTRACT-002 §1 gives `run_turn(..., spec=None, attachments, events: EventSink, parent)`; code takes `spec: AgentSpec, start, accepted`. `EventSink` does not exist. | CONTRACT-002:110-119; `src/tether/engine/agent.py:252` |
| F-07 | CONTRACT-002 §2 requires `ScopeBinder`, `SpecResolver`, `Bound`, `NeedsInput`; none exist. ADR-017 made scope kinds optional. | CONTRACT-002 §2; ADR-017 |
| F-08 | CONTRACT-002 §3 `SessionState` lists eight fields more than the four shipped; `ToolContext.read` lacks `value=`; `StopReason` is `str`, not a `Literal`. | `src/tether/types/execution.py:134,192` |
| F-09 | Contract names differ from shipped names: `InMemoryStore` is `MemorySessionStore`; `UnsupportedStore`, `InvalidCursor` and `CapabilityUnavailable` are reason codes on `Unsupported`, `ValueError` and `ExecutionDenied`; `ExecutionLimits` fields are `max_workers`, `max_worker_operations`, `approval_ttl_seconds`; CONTRACT-007 identity and storage error names are labels, not classes. | `src/tether/stores/memory.py:68`; `src/tether/types/execution.py:150,215-230`; `src/tether/stores/queries.py:60` |
| F-10 | Public names that no contract documents: `ArchiveLimits`, `ChangeGap`, `ContextError`, `SessionTurnLog`, `SqliteSettings`, several `tether.testing` doubles and suites, and `InvokeTool`/`AuxiliaryCall` commands. | `src/tether/client/__init__.py`; `src/tether/testing/` |
| F-11 | FR-54 client-origin tool command ships as `Client.invoke_tool` but is absent from `ClientProtocol`, FEAT-014 and the capability matrix. | `src/tether/client/operations.py:14` |
| F-12 | The PRD lists SQLite both as an optional P0 store and as a P2 item; the Feature Map promises FEAT-001..012, which were never authored (FEAT-016 links a missing FEAT-009). | `docs/helix/01-frame/prd.md` P0 item 3, P2 item 5, Feature Map |
| F-13 | ADR-002 and ADR-003 filenames still carry their superseded titles; the H1 and bodies match AGENTS.md. ADR-009 (accepted) reads as if SQLite were an early default with no amendment pointing at ADR-020. ADR-008 says the CLI uses only the standard library; the remote mode imports `httpx` from the `remote` extra. | ADR filenames; `src/tether/cli/remote.py:64` |
| F-14 | Fourteen ADRs (001, 004, 005, 010, 011, 014-022) are `proposed` while AGENTS.md treats them as binding and the code implements them. | ADR frontmatter |

### Specified and untested (ASSERTED_UNBACKED)

| ID | Finding | Evidence |
|----|---------|----------|
| F-15 | CONTRACT-006 error mappings for 429 `capacity_limited`, 501 `unsupported`, 503 `unavailable`/`outcome_uncertain`, 413 `limit_exceeded`, 400 `read_limit` and 409 `session_closed` have no web-api test. | `packages/web-api/src/tether_web_api/errors.py:40-76`; no hit in `packages/web-api/tests` |
| F-16 | CONTRACT-006 §8 decimal-string wire integers and the SSE `id` rule have only partial assertions. | `packages/web-api/tests/test_wire_schema.py` |
| F-17 | "The core reads no environment variable" holds today but no check enforces it. | AGENTS.md; `scripts/boundaries/policy.py` |
| F-18 | PRD metric "blocking sync I/O entry points = 0" cites a review check and API listing test that do not exist. | PRD Success Metrics; `tests/test_public_interface_boundaries.py` |
| F-19 | US-001..003 acceptance criteria are checked but no test carries their `@covers` tags; the closure audit covers only US-065..069. | `tests/packaging/test_acceptance_closure.py` |
| F-20 | Withdrawn: FR-64 non-default naming is covered by `tests/test_consumer_configuration.py::test_all_nested_worker_spans_use_selected_names_without_content` and `test_invalid_telemetry_namespace_refuses_before_execution`. | checked while building slice 12 |
| F-21 | STP-001 and the web-platform runbook cite `tests/test_consumer.py`, `tests/test_contract.py` and `tests/test_failure_diagnostics.py`, which do not exist here; they appear to belong to external consumer and observer suites. | STP-001 rows; `docs/helix/05-deploy/web-platform-runbook.md:107-108` |

### Broken or stale (STALE_PLAN and pins)

| ID | Finding | Evidence |
|----|---------|----------|
| F-22 | `opentelemetry-api` 1.45.1 has GHSA-mf5v-w3w3-f6cg (quadratic traceparent parsing); 1.45.2 fixes it. Pinned exactly in the `otel` extra and the dev group. | `uv audit --locked`; `pyproject.toml:29-31,48-50` |
| F-23 | CHANGELOG `Unreleased` omits the security and recovery fixes merged after v0.4.2; there are no entries before 0.4.0. | `CHANGELOG.md:3-11,52` |
| F-24 | `docs/embedding.md:20`, `docs/web-api.md:26` and `docs/remote-terminal.md:35` say "once 0.4.2 is published"; the web-api and web-ui READMEs call published distributions unreleased; `README.md:553` and `docs/release-publishing.md:3` describe the 0.1.0 state. | files cited |
| F-25 | The test plan says "Pending story framing" for FR-1..53 and calls FR-54..64 "next"; SD-001 says no features or stories exist; SD-002 leaves closed gaps unchecked; the implementation plan is `draft` with every box checked; STP-001 exit criteria are unchecked although closure evidence exists. | `docs/helix/03-test/test-plan.md:228-262`; SD-001:546-552; SD-002:187-191 |
| F-26 | `pydantic-ai-slim` is capped `<2.63` and locked at 2.59.0; 2.84.0 is current. The dev `openai` pin is 3.37.0 against 3.76.1. | `pyproject.toml:17` |
| F-27 | Every workflow action is pinned by tag; `pypa/gh-action-pypi-publish@release/v1` follows a branch on the publish path. CI pins uv 0.13.3; 0.14.0 is current. | `.github/workflows/publish.yml:56`; `checks.yml:43,84` |
| F-28 | The deployment checklist covers only 0.1.0; releases 0.2.0-0.4.2 have receipts but no checklist pointer. | `docs/helix/05-deploy/deployment-checklist.md:15` |
| F-29 | The performance workflow has never run; it needs a reserved self-hosted runner. | `gh run list --workflow performance.yml` |
| F-30 | The web API maps client errors by a `reason` attribute or the class name, but `StoreError` subclasses, `ReadLimit` and `RequestConflict` carry their contract code as `args[0]`. So 409 `session_closed`, `turn_in_progress` and `request_conflict` come out as 409 `conflict`; `ReadLimit` byte limits come out as 400 `read_limit` instead of 413 `limit_exceeded`; active-turn and follower limits come out as a non-retryable 400 instead of a retryable 429 `capacity_limited`; and `ResolutionConflict`, a subclass of `ExecutionDenied`, returns 403 `denied` instead of 409. Nothing sets the contract's `retry_after_seconds`. | `packages/web-api/src/tether_web_api/errors.py:48,83-84`; `src/tether/types/storage.py:17-43`; `src/tether/types/execution.py:356`; confirmed by independent review |
| F-31 | `scripts/verify-full.sh` does not pass on a macOS host on unmodified main: `test_otel_adapter.py::test_fork_resource_refresh_is_stripped` times out, and `test_remote_client.py::test_lost_target_cancel_response_retry_cannot_cancel_successor` and a Postgres pool setup in `test_history_bindings.py` fail under parallel load but pass alone. Recorded evidence comes from Linux; the CI `ci:full` web job is the working proof path. | local runs on 2026-12-25 |
| F-32 | Applying the `ci:full` label, at creation or later, starts a `labeled` run in the same concurrency group with `cancel-in-progress`, which cancels the `opened` or `synchronize` run. The `check` job is skipped on `labeled` events, so the pull request is left with a cancelled `check` and, from the cancelled run, a failed `evidence-gate` (its `web` result is `cancelled`). Hosted checks then show failures that a Linux reproduction of `make pr-check` does not have. | `.github/workflows/checks.yml` `concurrency`, `check.if`, `evidence-gate`; #144, #145, #146 Any other label also cancels the in-flight run. `paths-ignore` keeps docs-only pull requests from ever getting an `evidence-gate` result. |
| F-33 | Person names remain in governing artifacts: `prd.md:151`, CONTRACT-002:417, CONTRACT-003:501 and frontmatter `owner:` fields. The test plan line was fixed in PR #142. | independent review |
| F-34 | Governing artifacts still describe shipped work as beyond published 0.1.0: `prd.md:236,313`, CONTRACT-001:242, CONTRACT-002:308,417, CONTRACT-003:501, `implementation-plan.md:44,175`, TD-069:70. | independent review |
| F-35 | The environment-read rule (PR #146) cannot see indirect reads: `tether.adapters.databricks` runs the CLI with the inherited environment, the CLI bash tool inherits it, and `tether.cli.command` defaults `--root` to `Path.home()`. `tether_databricks/settings.py` claims to read no environment, and nothing enforces that claim. | independent review |
| F-36 | `opentelemetry-api` reaches every base install through `pydantic-ai-slim`, so a plain `novirhiza-tether` install can still resolve 1.45.1. The lock and the `otel` extra are fixed by PR #144. Tether never calls the vulnerable extractor. | independent review |
| F-37 | The runtime acceptance-closure audit fails on main with 84 errors: eight stale `full29` receipts, the manifest source identity, and a WP-31 path deleted by 1cd026c. The next release gate will fail on it. | independent review, second round |

### Simplification (advisory)

- CONTRACT-002 §11 `Interaction`/`drive` duplicates what the CLI and TUI already do over `Client`.
  Dropping it from the contract removes a port with no implementation and no consumer.

## Prioritization Rules

- Security and broken gates first, then gaps where an accepted specification is ahead of code,
  then missing tests for specified behavior, then stale documents.
- A slice that changes a public contract, an accepted ADR, or a lifecycle status waits for an
  owner decision; the Owner Questions section carries it.
- Small, one-concern slices on main rank above larger ones at equal value. Slices that share a
  file are ordered, never stacked.
- Every slice that adds tests regenerates `scripts/test-inventory.txt` with `make test-inventory`,
  and every non-markdown slice proves the full suite, either with `scripts/verify-full.sh` evidence
  committed last or with the `ci:full` label applied when the pull request opens (F-31). Both files are
  regenerated on rebase, never hand-merged.

## Backlog Items

Model: Sonnet for mechanical or doc work, Opus for new port suites and design-adjacent work.
Size: S under a day, M one to three days, L more.

| Rank | Priority | Item | Closes | Proof | Size | Model | Depends on | Touches | Status |
|------|----------|------|--------|-------|------|-------|------------|---------|--------|
| 1 | P0 | Pin OpenTelemetry to the patched release | F-22 | `uv audit --locked` clean for otel; otel tests; CI `ci:full` full suite | S | Sonnet | none | `pyproject.toml`, `uv.lock` | merged as PR #144 |
| 2 | P1 | Bring release docs up to date with 0.4.2 | F-23 (Unreleased), F-24 | Each claim traced to a merged commit or release tag | S | Sonnet | none | `CHANGELOG.md`, `README.md`, `docs/*.md`, `packages/web-api/README.md`, `packages/web-ui/README.md` | merged as PR #143 |
| 3 | P1 | Test the web API Problem Details error mapping | F-15 | New parametrized route tests in `packages/web-api/tests` | S | Sonnet | none | `packages/web-api/tests/`, `scripts/test-inventory.txt` | PR #145 (409/413 rows wait on 23) |
| 4 | P1 | Enforce that the core reads no environment variable | F-17 | Boundary rule plus negative controls | S | Sonnet | none | `scripts/boundaries/`, `tests/test_layers.py`, `scripts/test-inventory.txt` | PR #146 |
| 5 | P1 | Reconcile test plan and solution designs with shipped state | F-25 (body text only) | Each statement cites a test path or commit | S | Sonnet | none | `docs/helix/03-test/test-plan.md`, SD-001, SD-002 | merged as PR #142 |
| 6 | P1 | `policy_suite` conformance suite run against `AllowAll` and the shipped policies | F-01, F-03 (Policy) | Suite passes on conforming dummies; a deliberately non-conforming dummy fails each case | M | Opus | none | `src/tether/testing/conformance/`, `tests/` | PR #149 |
| 7 | P1 | `history_provider_suite` run against `MemoryHistory`, JSONL and Postgres history | F-02 (suite only; dummy names wait on Q1) | Suite passes on each provider; negative controls | M | Opus | none | `src/tether/testing/conformance/`, `tests/` | PR #150 |
| 8 | P1 | `provider_suite` and `guard_suite` with dummy Provider and ResultGuard | F-01, F-03 | Suites plus negative controls | M | Opus | 6 (shares conformance module) | `src/tether/testing/`, `tests/` | ready after 6 |
| 9 | P1 | Async-only public surface check: public I/O methods are coroutines; no `time.sleep` or `run_sync` in `src/` | F-18 | Test that walks the public surface; boundary rule with negative controls | S | Sonnet | 4 (same checker files) | `scripts/boundaries/`, `tests/` | ready after 4 |
| 10 | P2 | Web wire tests for decimal-string integers and the SSE `id` rule, Python and TypeScript sides | F-16 | Wire schema and client-ts tests | S | Sonnet | 3 | `packages/web-api/tests/`, `packages/client-ts/` | ready after 3 |
| 11 | P2 | Tag US-001..003 criteria with `@covers` and extend the closure audit to them | F-19 | Closure audit fails when a tag is removed | S | Sonnet | none | `tests/test_consumer_*.py`, `tests/packaging/test_acceptance_closure.py` | PR #152 |
| 12 | P2 | Test non-default `span_prefix` and `attribute_namespace` | F-20 | Span names and attributes asserted under a custom namespace | S | Sonnet | none | `tests/` | closed: already covered (F-20) |
| 13 | P2 | Mark external-suite citations in STP-001 and the runbook as external gates | F-21 | Every cited path resolves or is labeled external | S | Sonnet | 5 | STP-001, web-platform runbook | PR #156 |
| 14 | P2 | Patch-level pin refresh (pydantic, psycopg, fastapi, httpx, databricks-sdk, ruff, hypothesis) and the CI uv pin | F-26 (patch only), F-27 (uv) | Full-suite evidence; `uv lock --check` under the new uv | S | Sonnet | 1 (same lock) | `pyproject.toml`, `packages/*/pyproject.toml`, `uv.lock`, workflows | ready (1 merged) |
| 15 | P2 | Pin workflow actions by commit SHA, publish path first | F-27 | Workflows run green; no tag refs remain | S | Sonnet | none | `.github/workflows/` | merged as PR #148 |
| 16 | P2 | ADR doc drift: amendment note on ADR-009 pointing at ADR-020; refresh the architecture ADR status table | F-13 (ADR-009, table) | Table matches ADR frontmatter | S | Sonnet | none | ADR-009, `architecture.md` | merged as PR #147 |
| 17 | P2 | Changelog backfill for 0.1.0-0.3.2 from release evidence; deployment checklist points at per-release receipts | F-23 (backfill), F-28 | Every entry links a receipt | S | Sonnet | 2 | `CHANGELOG.md`, deployment checklist | PR #157 |
| 18 | P2 | `pydantic-ai-slim` qualification spike from 2.59 toward current | F-26 | SPIKE record; full suite and replay corpus under the raised cap | L | Opus | 14 | `pyproject.toml`, `uv.lock`, `src/tether/runtime/pydantic_ai/`, spike docs | ready (spike only) |
| 19 | P2 | Contract text refresh to shipped names and Engine surface | F-06..F-11 | Every contract identifier resolves in code | M | Sonnet | Q1, Q2 | CONTRACT-002, -003, -006, -007 | shipped names and extras wait on owner question 12; the missing parts are slices E1-E22 |
| 20 | P2 | Map provider context-window rejection to `context_window_exceeded` | F-04 | Adapter test per qualified dialect | S | Sonnet | Q3 | `src/tether/adapters/pydantic_ai/`, `tests/` | blocked on owner |
| 21 | P3 | Read-only tool listing on `Client` and the wire schema | F-05 | Client, HTTP and remote parity tests | M | Opus | Q4 | `src/tether/client/`, `packages/web-api/`, `packages/client-ts/` | PR #162 (in-process); HTTP, remote and TypeScript parity is slice 21b |
| 23 | P0 | Give the store errors a contract `reason` (or map by class) so the web API emits 409 `session_closed`/`turn_in_progress` and 413 `limit_exceeded`; then test those rows | F-30 | Route tests for each row | S | Sonnet | 3 | `src/tether/types/`, `packages/web-api/src/tether_web_api/errors.py`, `packages/web-api/tests/` | PR #161 |
| 24 | P2 | Make the three host-sensitive tests pass under macOS parallel load, or mark the platform profile they require | F-31 | `scripts/verify-full.sh` green on macOS | M | Opus | none | `tests/test_otel_adapter.py`, `tests/client/test_remote_client.py`, Postgres fixtures | ready |
| 22 | P3 | PRD and FEAT text: SQLite priority, Feature Map, FR-65..70 priority, `invoke_tool` capability | F-11, F-12 | PRD statements match FEAT and ADR-020 | S | Sonnet | Q5 | `prd.md`, FEAT-014 | blocked on owner |
| 25 | P1 | Stop the `ci:full` label from cancelling the routine run: key the concurrency group on the event action for `labeled` events, or run `check` on a `ci:full` `labeled` event | F-32 | A pull request opened with the label, and one labeled later, each keep a completed `check` and a `web`-backed `evidence-gate` | S | Sonnet | 15 (same file) | `.github/workflows/checks.yml` | PR #151 (merge waits on the owner) |
| 26 | P2 | Roles-only cleanup of person names in governing artifacts, paired with Q9 | F-33 | Grep of added and governing text finds no person name; evidence receipts stay | S | Sonnet | Q9 | `prd.md`, CONTRACT-002, CONTRACT-003, frontmatter | PR #159 (outside ADRs); ADR files follow after #160 |
| 27 | P2 | Replace "beyond published 0.1.0" with the shipped release in governing artifacts | F-34 | Each sentence cites a tag or receipt | S | Sonnet | Q5 (PRD), Q1 (contracts) | `prd.md`, CONTRACT-001..003, implementation plan, TD-069 | blocked on owner |
| 28 | P2 | Record indirect environment reads as known gaps; scope the rule to `tether_databricks` or drop its docstring claim | F-35 | Rule or documentation covers each listed path | S | Sonnet | 4 | `scripts/boundaries/`, `AGENTS.md` or concerns | ready after 4 |
| 29 | P3 | Changelog line for the OpenTelemetry pin | F-22 | Unreleased names the advisory | S | Sonnet | 1, 2 | `CHANGELOG.md` | PR #155 |
| 30 | P1 | Refresh the acceptance-closure receipts and manifest source identity, and repair the deleted WP-31 path, so the runtime closure audit passes on main | F-37 | `scripts/audit_web_closure.py` reports no errors on main; hosted full-suite receipts recorded | M | Opus | hosted full suite on main | `docs/helix/04-build/evidence/web-platform/`, `scripts/web_closure.py` | ready (needs a hosted run) |
| 31 | P3 | Refuse the attribute name `os` on any receiver, closing string-keyed access through a re-exported `os` (`vars(shutil.os)[...]`, `getattr(shutil.os, name)`) | F-35 | Control per route; real tree passes | S | Sonnet | 4 | `scripts/boundaries/imports.py`, `tests/test_layers.py` | ready after 4 |
| 32 | P2 | Accept the ADRs that ship in 0.4.2 and rename the ADR-002/003 files | F-13 (filenames), F-14 | Each accepted ADR cites shipping code | S | Sonnet | none | ADR frontmatter, `architecture.md` | PR #160 (ADR-017 stays proposed, owner question 14) |
| 33 | P2 | Agent commits use roles only | owner question 9 | `AGENTS.md` rule text | S | Sonnet | none | `AGENTS.md` | PR #158 |
| 34 | P2 | Remote client parity for 429 `capacity_limited`: carry the limit kind on the wire, or a parity test that records the decision | review of PR #161 | Local and remote raise the same class for each limit | S | Sonnet | 23 | `src/tether/client/remote/wire.py`, tests | ready after 23 |
| 35 | P3 | One error-code table shared by the web API and the remote client, or a round-trip test over every row | review of PR #161 | Every row round-trips | S | Sonnet | 23 | `packages/web-api/src/tether_web_api/errors.py`, `src/tether/client/remote/wire.py` | ready after 23 |
| 36 | P3 | Tool listing over HTTP, remote client and TypeScript client (slice 21b) | F-05 | Parity tests; regenerated schema and TS types | M | Opus | 21, 23 | `packages/web-api/`, `src/tether/client/remote/`, `packages/client-ts/` | ready after 21 and 23 |

Slices 3, 4, 6, 7 and 11 (PRs #145, #146, #149, #150, #152) each regenerate `scripts/test-inventory.txt`, and #148 and #151 both edit the workflow files; each non-markdown slice
rewrites `.ci/evidence/full-suite.json`. Whichever merges second regenerates both on rebase.

## Engine and approval build slices (owner answers 1 and 2)

The owner kept CONTRACT-002 as written and chose to build its missing parts, and to build the
approval drivers. The contract is the specification. Every change is additive: `spec` becomes
optional, `start` and `accepted` stay, new Engine ports default to dummies that write no new journal
entries, and new `SessionState` fields default so stored bytes stay identical. `MemoryHistory`
(`src/tether/testing/execution.py:44`) is not a history provider: it implements only `put` and a
single-message `read`, with no batch read, capabilities or `bind_exchange`. It stays as it is, and
E13-E14 add the CONTRACT-005 dummies beside it. Lanes A-E run in parallel; slices within a lane are
sequential. Every slice adds tests, regenerates the inventory, and proves the full suite.

| Rank | Lane | Item | Contract | Where | Proof | Depends on | Size | Model | Status |
|------|------|------|----------|-------|-------|------------|------|-------|--------|
| E1 | A | `StopReason` Literal | CONTRACT-002 §1 | `src/tether/types/execution.py`, wire schema | Every emitted and stored value validates; unknown refused | owner question 12 | S | Sonnet | waits on owner |
| E2 | A | `run_turn(attachments=)` | §1 | `src/tether/engine/agent.py` | Attachments reach the message and digest; conflict with `start` refused | none | S | Sonnet | ready |
| E3 | B | `ScopeBinder`, `SpecResolver`, `Bound`, `NeedsInput` and core dummies `NoScope`, `FixedSpec`, `RequestedSpec` | §2, ADR-017 | `types/execution.py`, `engine/governance.py` | Validation; dummies async and copying | none | S | Opus | ready |
| E4 | B | `scope_binder_suite`, `spec_resolver_suite` | §12, AGENTS.md | `testing/conformance/governance.py` | Pass on dummies; one negative control per case | E3, 6 | M | Opus | ready after E3 and 6 |
| E5 | B | Resolve the spec in the turn; `run_turn(spec=None)` | §2, §8 step 2 | `engine/agent.py`, `engine/starts.py` | Once per turn; `NeedsInput` ends `scope_required` with no model call; default journals byte-identical | E3, E1, owner question 11 | M | Opus | waits on owner |
| E6 | B | Bind scope in the turn | §2, §8 step 3 | `engine/starts.py`, `engine/agent.py` | Bound values reach `AuthzRequest.held` on every store | E5 | M | Opus | after E5 |
| E7 | C | `SessionState.model`, `effort`, `disabled_tools` | §3 | `types/execution.py`, `stores/projection.py` | Defaults keep bytes; round-trip on every store and archive | none | S | Sonnet | ready |
| E8 | C | Engine reads those settings | §3 | `engine/agent.py`, `engine/tools.py` | Model override, effort mapping, disabled tool denied with no dispatch | E7 | M | Opus | after E7 |
| E9 | C | Derived `through_index`, `unresolved_effects` | §3 | `stores/projection.py` | Equal on every store and after reopen; prefix property | E7 | S | Opus | after E7 |
| E10 | C | Derived `pending`, `history_refs` | §3 | `stores/projection.py` | Matches journal-reconstructed pending; scope kept; not persisted | E9 | M | Opus | after E9 |
| E11 | D | `Interaction` with `AutoApprove`, `AutoDecline`, `ScriptedAnswers` and `interaction_suite` | §11 | `src/tether/client/interaction.py` | Valid answers; scripted answers refuse when exhausted | none | S | Sonnet | ready |
| E12 | D | `drive(client, session_id, text, interaction)` | §11 | `src/tether/client/interaction.py` | In-process and remote clients; approve, decline, multi-pending, superseded | E11 | M | Opus | after E11 |
| E13 | E | `InMemoryHistory` full `HistoryProvider` dummy | CONTRACT-005 | `src/tether/testing/history.py` | Passes `history_provider_suite` | 7 | M | Opus | ready after 7 |
| E14 | E | `ScriptedHistory` dummy | CONTRACT-005 | `src/tether/testing/history.py` | Each scripted status reaches the engine as `context_unavailable` with no egress | E13 | S | Opus | after E13 |
| E15 | A | `EventSink` port, dummies, suite | §1, Errors | `types/execution.py`, `tether.testing` | A raising sink drops the event and leaves the turn unchanged | owner question 13 | S | Opus | waits on owner |
| E16 | A | `events=` on `run_turn`, `answer`, `resume` | §1 | `engine/agent.py`, `engine/run.py` | Commit order; sink failures never change commits | E15, E2 | M | Opus | waits on owner |
| E17 | A | `parent=` on the turn methods | §1 | `engine/agent.py` | Turn span is a child of the parent | E16, owner question 13 | S | Opus | waits on owner |
| E18 | A | `ToolContext.read(value=)` | §4 | `types/execution.py`, `engine/tools.py` | Bounded; never in audit or spans | owner question 13 | S | Sonnet | waits on owner |
| E19 | B | `resume_planner_suite` | §12 | `testing/conformance/resume.py` | Every §10 row; prefix property | E4 | M | Opus | after E4 |
| E20 | B | `approval_suite` | §12, §9 | `testing/conformance/approval.py` | Every §9 row with controls | E19 | M | Opus | after E19 |
| E21 | A | Failing provider step hooks end `provider_error` (today `model_denied`) | §4 | `engine/run.py`, `engine/providers.py` | Hook raise ends `provider_error` with no egress; changelog line | E1, 8 | S | Opus | after E1 and 8 |
| E22 | D | `ConsoleInteraction` | §11 | `src/tether/cli/interaction.py` | Scripted stdin; EOF declines | E11 | S | Sonnet | after E11 |

`context_executor_suite` is named in §12 but CONTRACT-004 defines no context executor, so no slice
tests it.

## Selection for Next Iteration

- Slices 1-5 are open as draft pull requests #144, #143, #145, #146 and #142.
- Next: 23 first (a P0 bug fix to wrong status codes), then 6 and 7 in parallel (Opus), 11 and 12 in parallel (Sonnet), then 23, 8, 9 and 10 as their
  predecessors merge; 24 any time. 6 and 7 win because AGENTS.md makes a conformance suite a condition of every
  port and CONTRACT-002 and -005 specify them.

## Owner Questions

1. **CONTRACT-002 Engine surface.** Should the contract be revised to the shipped `run_turn`
   signature, without `EventSink`, `ScopeBinder`/`SpecResolver` or the extra `SessionState`
   fields? Recommendation: yes. Four releases shipped the current surface and ADR-017 already made
   scope kinds optional. The `InMemoryHistory`/`ScriptedHistory` names should become the shipped
   `MemoryHistory` in the same pass.
2. **CONTRACT-002 §11 `Interaction`.** Should `Interaction`, `drive` and the `AutoApprove`/
   `ScriptedAnswers` drivers be dropped from the contract or built? Recommendation: drop them; the
   CLI and TUI already drive approvals through `Client`.
3. **`context_window_exceeded`.** Should the ModelPort keep this error and require adapters to map
   it? Recommendation: keep it and map it for the selected OpenAI-compatible dialect only, with
   other dialects reporting the generic rejection until qualified.
4. **FR-7 tool listing.** Should `Client` gain a read-only tool listing, or should FR-7 drop that
   clause? Recommendation: add it as an additive, READ_SESSION-gated capability, since the PRD
   requires it and the HTTP parity work makes it cheap.
5. **PRD maintenance.** May the PRD be edited to remove SQLite from P2, replace the FEAT-001..012
   promise with "governed by the PRD and contracts", and re-rank delivered FR-65..70?
   Recommendation: yes; each edit records shipped fact and changes no requirement's strength.
6. **Proposed ADRs.** Should ADR-001, 004, 005, 010, 011 and 014-022 move to `accepted`, and
   ADR-002/003 files be renamed to their current titles? Recommendation: accept those that ship in
   0.4.2 and rename both files in one pass.
7. **Acceptance closure evidence.** Do script and installed-package gates count as passing
   evidence for the nine STP-001 criteria without a pytest `@covers` citation? Recommendation: yes,
   with each one cited in the acceptance-closure record, then tick the STP-001 exit criteria and
   mark the implementation plan complete.
8. **npm packages.** Should `@tether/client`, `@tether/react` and `@tether/ui` get a first release,
   or stay workspace-only at `0.2.0-dev.0`? Recommendation: stay workspace-only until a consumer
   asks for them; `docs/react.md` should then stop showing an `npm install` line.
10. **OpenTelemetry floor.** Should the base dependencies add `opentelemetry-api>=1.45.2`,
   making a transitive dependency direct, so that plain installs cannot resolve the vulnerable
   release? Recommendation: yes, with the reason recorded; Tether never calls the vulnerable
   extractor, so this is defense in depth.
9. **Commit trailer.** AGENTS.md asks for a `Co-authored-by:` trailer naming the person directing
   the session; this pass's instructions forbid person names in commits. Which rule governs agent
   commits? Recommendation: amend AGENTS.md to accept a role-only trailer.

### Owner answers (2026-12-25)

- Question 1: build the missing CONTRACT-002 parts; the contract stays as written (slices E1-E22).
- Question 2: build the approval drivers (E11, E12, E22).
- Question 4: add the read-only tool listing (slice 21, PR #162).
- Question 6: accept the ADRs that ship in 0.4.2 and rename the two files (PR #160).
- Question 9: roles only in agent commits; amend the repository rule (PR #158).
- Still with the owner: PR #151, questions 3, 5, 7, 8 and 10.

11. **Spec resolution order.** CONTRACT-002 §8 resolves the spec after `turn_started`, which records
    the resolved spec. Recommendation: resolve under the lease before `turn_started` and amend §8.
12. **Shipped extras.** Extra stop reasons, `run_turn` keywords and renamed types the contracts do
    not list. Recommendation: record them as additive contract notes.
13. **Undefined shapes.** The `EventSink` event type, `parent`, and `read(value=)`. Recommendation:
    a short additive contract paragraph.
14. **ADR-017.** Its optional scope and guard packages are not built. Recommendation: keep it
    proposed until they are.
15. **429 retry delay source.** CONTRACT-006 names none. Recommendation: send it only when the host
    supplies one.
