# 0.4.1 candidate qualification (recorded 2026-12-17)

Candidate: `9fedb3eba57c6b82df5e28c436809b78d07b38ac`, which is main at `ec812a0` (merge of pull
request 118) plus the 0.4.1 version bump and release notes. The commits after it change only the
changelog, the release notes and this receipt. The release commit is
`17e3a301743357c9cb3b0fadae55c4aa2899b251` (merge of pull request 119); all four 0.4.1 tags point at
it. Publication: [release-041-publication-20261217.md](release-041-publication-20261217.md).

## Changes since 0.4.0

See the [release notes](../../../releases/0.4.1.md). Nothing is breaking.

## Complete gate

| Platform | Ref | Python | Result | Tests passed | Coverage |
|---|---|---|---|---|---|
| Linux x86_64, GitHub-hosted `ubuntu-24.04` ([run](https://github.com/DocumentDrivenDX/tether/actions/runs/50160643762)) | `9fedb3e` | 3.11.17 | **pass** (`Release gate`) | 4,021 | 86% |
| Linux aarch64, GitHub-hosted `ubuntu-24.04-arm` ([run](https://github.com/DocumentDrivenDX/tether/actions/runs/50160643762)) | `9fedb3e` | 3.11.17 | **pass** (`Release gate`) | 4,021 | 86% |
| Linux x86_64, GitHub-hosted `ubuntu-24.04`, release commit ([run](https://github.com/DocumentDrivenDX/tether/actions/runs/50165737346)) | `17e3a30` | 3.11.17 | **pass** (`Release gate`) | 4,021 | 86% |
| Linux aarch64, GitHub-hosted `ubuntu-24.04-arm`, release commit ([run](https://github.com/DocumentDrivenDX/tether/actions/runs/50165737346)) | `17e3a30` | 3.11.17 | **pass** (`Release gate`) | 4,021 | 86% |

## Dependency ranges

No published range and no locked version changed after 0.4.0, so the dependency matrix did not run
again. The runs at both ends of each range are in the
[0.4.0 qualification](release-040-qualification-20261215.md#dependency-ranges).

## Installed packages

From one local build of the candidate, `scripts/check_distribution.py` passed for the base,
`openai`, `tui`, `tui-openai`, `postgres`, `embedded-postgres` and `otel` profiles on macOS arm64.
The three companion packages built, the web UI without its browser assets. These files are for
qualification only; the release build comes from the tag.

## Not covered

- `make check` as a whole was not run on macOS for this candidate.
- The complete suite did not run at the lowest and highest dependency versions with the changes
  made after 0.4.0.
- No live model or gateway run was made for this candidate.
- The measured times in the release notes come from the pull requests that made each change, on a
  local PostgreSQL 18. They were not measured again on the candidate, or on a remote database.
- 0.4.0 and 0.4.1 processes sharing one PostgreSQL store were judged from the code, not run together.
- `pydantic-ai-slim` 2.63.0 and later remain excluded, not qualified.
- Fresh installs from the public index are in the publication receipt.
