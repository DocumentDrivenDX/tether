# 0.4.2 candidate qualification (recorded 2026-12-19)

Candidate: `1fee2a987bc4a3e36f3b32752b8cc1187c1117cf`, which is main at `f4e0410` (merge of pull
request 122) plus the 0.4.2 version bump and release notes. The commits after it change only the
release notes and this receipt. The release commit is
`d91416014ce83e0997e4a7e4f980c6524ae62f28` (merge of pull request 124); all four 0.4.2 tags point at
it. Publication: [release-042-publication-20261219.md](release-042-publication-20261219.md).

## Changes since 0.4.1

See the [release notes](../../../releases/0.4.2.md). Nothing is breaking. The changes come from
pull requests 121, 123 and 122.

## Complete gate

| Platform | Ref | Python | Result | Tests passed | Coverage |
|---|---|---|---|---|---|
| Linux x86_64, GitHub-hosted `ubuntu-24.04` ([run](https://github.com/DocumentDrivenDX/tether/actions/runs/50537282298)) | `1fee2a9` | 3.11.17 | **pass** (`Release gate`) | 4,057 | 86% |
| Linux aarch64, GitHub-hosted `ubuntu-24.04-arm` ([run](https://github.com/DocumentDrivenDX/tether/actions/runs/50537282298)) | `1fee2a9` | 3.11.17 | **pass** (`Release gate`) | 4,057 | 86% |
| Linux x86_64, GitHub-hosted `ubuntu-24.04`, release commit ([run](https://github.com/DocumentDrivenDX/tether/actions/runs/50543133654)) | `d914160` | 3.11.17 | **pass** (`Release gate`) | 4,057 | 86% |
| Linux aarch64, GitHub-hosted `ubuntu-24.04-arm`, release commit ([run](https://github.com/DocumentDrivenDX/tether/actions/runs/50543133654)) | `d914160` | 3.11.17 | **pass** (`Release gate`) | 4,057 | 86% |

## Dependency ranges

No published range and no locked version changed after 0.4.1, so the dependency matrix did not run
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
  made after 0.4.1.
- No live model or gateway run was made for this candidate.
- The lower policy-check counts in the release notes come from the tests of pull requests 122 and
  121; no deployment timing was measured.
- 0.4.1 and 0.4.2 processes sharing one store were judged from the code, not run together.
- `pydantic-ai-slim` 2.63.0 and later remain excluded, not qualified.
- Fresh installs from the public index are in the publication receipt.
