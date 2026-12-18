# 0.4.1 publication receipt (recorded 2026-12-17)

Machine-readable form: [release-041-publication-20261217.json](release-041-publication-20261217.json).

All four 0.4.1 packages come from one source commit, `17e3a301743357c9cb3b0fadae55c4aa2899b251` (merge of
pull request 119). Each annotated tag points at it. Each GitHub release is immutable, and its
downloaded assets passed `verify_release_artifacts.py verify-release` before upload. PyPI
received the files through the trusted-publisher workflow (`publish.yml`), dispatched once per
package. PyPI's SHA-256 for every file equals the GitHub asset digest and the release manifest.
Timestamps are UTC.

| Package | Tag | GitHub release published | Publish run |
|---|---|---|---|
| `novirhiza-tether` | [v0.4.1](https://github.com/DocumentDrivenDX/tether/releases/tag/v0.4.1) | 2026-12-17T22:03:40Z | [50168664192](https://github.com/DocumentDrivenDX/tether/actions/runs/50168664192) |
| `novirhiza-tether-web-api` | [web-api-v0.4.1](https://github.com/DocumentDrivenDX/tether/releases/tag/web-api-v0.4.1) | 2026-12-17T22:03:49Z | [50168833603](https://github.com/DocumentDrivenDX/tether/actions/runs/50168833603) |
| `novirhiza-tether-web-ui` | [web-ui-v0.4.1](https://github.com/DocumentDrivenDX/tether/releases/tag/web-ui-v0.4.1) | 2026-12-17T22:03:56Z | [50168991059](https://github.com/DocumentDrivenDX/tether/actions/runs/50168991059) |
| `novirhiza-tether-databricks` | [databricks-v0.4.1](https://github.com/DocumentDrivenDX/tether/releases/tag/databricks-v0.4.1) | 2026-12-17T22:04:04Z | [50169129617](https://github.com/DocumentDrivenDX/tether/actions/runs/50169129617) |

## Files

| File | SHA-256 | PyPI upload |
|---|---|---|
| `novirhiza_tether-0.4.1-py3-none-any.whl` | `dc2faec98f0d391840a09a1259efa2801a6393f55be2f5f913581c388690d885` | 2026-12-17T22:04:57Z |
| `novirhiza_tether-0.4.1.tar.gz` | `419627a27ab55db75527413b08906a05b2b54dcf2167db65e8b5433ed337804a` | 2026-12-17T22:04:59Z |
| `novirhiza_tether_web_api-0.4.1-py3-none-any.whl` | `08e1435167b4509e86707208ed25fe829ef1c086bd71cea6407df044f71bcc4c` | 2026-12-17T22:05:47Z |
| `novirhiza_tether_web_api-0.4.1.tar.gz` | `5a819371e7a1cd54c3f87700b5184031aff2896eb58110e5e0fafdb103cb6330` | 2026-12-17T22:05:49Z |
| `novirhiza_tether_web_ui-0.4.1-py3-none-any.whl` | `94d0bcfdcd0a5b7ff80217fcf8d1764a6ad8a875be3ea0d9c71ab92674cb7ad9` | 2026-12-17T22:06:30Z |
| `novirhiza_tether_web_ui-0.4.1.tar.gz` | `759395cfcc0fac68f8642229dba42ac4efda422f06cc3cdc0c5d42c9050cc424` | 2026-12-17T22:06:31Z |
| `novirhiza_tether_databricks-0.4.1-py3-none-any.whl` | `29d9051082d87a7246ae859fbc2d299cbd98c046d2e7c89997243615d6a939a2` | 2026-12-17T22:07:08Z |
| `novirhiza_tether_databricks-0.4.1.tar.gz` | `56911728785dca58be91af606ff4a4efb82d82ed2f12948f08cc50d84e306b5c` | 2026-12-17T22:07:09Z |

Before the tags were pushed, the core wheel passed `scripts/check_distribution.py` for the base,
`openai`, `tui`, `tui-openai`, `postgres`, `embedded-postgres` and `otel` profiles, and the four
wheels were installed together from the local files into a fresh Python 3.11 environment and
imported.

**The core source archive has no browser package sources.** `packages/client-ts`, `packages/react` and
`packages/ui` are in the 0.4.0 archive and not in this one, as in 0.3.1 and 0.3.2. The core was built
after `npm ci` in the same checkout. A build from a clean clone of the tag has them, and its wheel is
identical to the published one. Nothing that Python installs is affected: the published archive
builds, installs and imports. Take the browser sources from the tag. The
[deployment checklist](../../05-deploy/deployment-checklist.md) now gives the order.

## Complete gate

Source qualification: [release-041-qualification-20261217.md](release-041-qualification-20261217.md).

| Run | Ref | Platforms | Result |
|---|---|---|---|
| [Release gate 50160643762](https://github.com/DocumentDrivenDX/tether/actions/runs/50160643762) | `9fedb3e` (candidate) | Linux x86_64 and aarch64 | pass on both: 4,021 tests, 86% |
| [Release gate 50165737346](https://github.com/DocumentDrivenDX/tether/actions/runs/50165737346) | `17e3a30` (release commit) | Linux x86_64 and aarch64 | pass on both: 4,021 tests, 86% |
| [Release gate 50169300088](https://github.com/DocumentDrivenDX/tether/actions/runs/50169300088) | `v0.4.1` | Linux x86_64 and aarch64 | pass on both: 4,021 tests, 86%, plus fresh public-index installs |

## Fresh installs from the public index

`scripts/index_install_smoke.py 0.4.1`, run by Release gate 50169300088, installed these profiles of
`novirhiza-tether` from `https://pypi.org/simple` into new environments and imported the package:
base, `postgres`, `openai`, `tui`, `otel`. All passed on Linux x86_64 and aarch64. The JSON form lists
the resolved versions.

On macOS arm64 with Python 3.11.17, `novirhiza-tether[postgres]`, `-web-api`, `-web-ui` and
`-databricks` 0.4.1 installed together from `https://pypi.org/simple` into a fresh environment
with no cache, and all four imported. Resolved versions: `pydantic` 2.14.4, `pydantic-ai-slim`
2.62.0, `anyio` 4.16.0 and `psycopg` 3.3.10.

## Not covered here

- No public-index install of the companion packages ran on Linux.
- `make check` as a whole was not run on macOS for this release.
- No live model or gateway run was made for this release.
