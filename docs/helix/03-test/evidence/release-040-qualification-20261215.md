# 0.4.0 candidate qualification (recorded 2026-12-15)

Candidate: `7e9f99550214efa6369085e5b075b1541540261c`, which is main at `6985d21` (merge of pull
request 110) plus the 0.4.0 version bump, release notes and packaging checks. The commit that adds
this receipt changes only documents and evidence. The release commit is
`9f536d7933e3675ec88028fff3b3ee67c6116527` (merge of pull request 111); all four 0.4.0 tags point
at it. Publication: [release-040-publication-20261215.md](release-040-publication-20261215.md).

## Changes since 0.3.2

See the [release notes](../../../releases/0.4.0.md). One change is breaking: `ClientHost` and
`Client` can no longer be constructed directly.

## Complete gate

| Platform | Ref | Python | Result | Tests passed | Coverage |
|---|---|---|---|---|---|
| Linux x86_64, GitHub-hosted `ubuntu-24.04` ([run](https://github.com/DocumentDrivenDX/tether/actions/runs/49682305912)) | `7e9f995` | 3.11.17 | **pass** (`Release gate`) | 3,974 | 86% |
| Linux aarch64, GitHub-hosted `ubuntu-24.04-arm` ([run](https://github.com/DocumentDrivenDX/tether/actions/runs/49682305912)) | `7e9f995` | 3.11.17 | **pass** (`Release gate`) | 3,974 | 86% |
| Linux x86_64, GitHub-hosted `ubuntu-24.04`, release commit ([run](https://github.com/DocumentDrivenDX/tether/actions/runs/49686270586)) | `9f536d7` | 3.11.17 | **pass** (`Release gate`) | 3,974 | 86% |
| Linux aarch64, GitHub-hosted `ubuntu-24.04-arm`, release commit ([run](https://github.com/DocumentDrivenDX/tether/actions/runs/49686270586)) | `9f536d7` | 3.11.17 | **pass** (`Release gate`) | 3,974 | 86% |

## Dependency ranges

No published range changed, but both lock files were refreshed after 0.3.2, so
`scripts/dependency_matrix.py` ran again at both ends. Each run is the complete suite on macOS
arm64 with Python 3.11.17 at `7e9f995`.

| Profile | `pydantic` | `pydantic-ai-slim` | `anyio` | `psycopg` | Result | Tests passed | Coverage |
|---|---|---|---|---|---|---|---|
| [lowest](dependency-matrix-lowest-20261215.json) | 2.12.0 | 2.59.0 | 4.15.1 | 3.3.6 | pass | 3,974 | 86% |
| [highest](dependency-matrix-highest-20261215.json) | 2.14.4 | 2.62.0 | 4.16.0 | 3.3.10 | pass | 3,974 | 86% |

pydantic 2.14.4 is newer than the [previous matrix](dependency-matrix-20261106.md), so
`tests/test_replay_version_corpus.py` now accepts it as well.

## Installed packages

From one local build of the candidate, `scripts/check_distribution.py` passed for the base,
`openai`, `tui`, `tui-openai`, `postgres`, `embedded-postgres` and `otel` profiles on macOS arm64.
The `otel` check is new and covers the import only. The three companion packages built. These
files are for qualification only; the release build comes from the tag.

## Known flaky test

An earlier highest-version run, at `3fe2aa9`, stopped at
`tests/test_pg_oracle_unit_controls.py::test_cleanup_child_kills_live_process_and_drains_reader`
(`managed_peer_group_absence_unconfirmed`). The same file then failed once in eight runs with the
locked versions, so the newer dependencies are not the cause. It was seen on macOS only. The test
covers a qualification script that the packages do not contain. The run recorded above passed.

## Not covered

- `make check` as a whole was not run on macOS for this candidate. The complete suite passed there
  in both dependency runs.
- No live model or gateway run was made for this candidate. The gateway cache counts have an
  earlier [live receipt](databricks-gateway-cache-counts-20261108.md). The empty tool-argument fix
  is covered by fabricated replies only.
- `pydantic-ai-slim` 2.63.0 and later remain excluded, not qualified.
- Fresh installs from the public index are in the publication receipt.
