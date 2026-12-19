# 0.4.2 publication receipt (recorded 2026-12-19)

Machine-readable form: [release-042-publication-20261219.json](release-042-publication-20261219.json).

All four 0.4.2 packages come from one source commit, `d91416014ce83e0997e4a7e4f980c6524ae62f28` (merge of
pull request 124). Each annotated tag points at it. Each GitHub release is immutable, and its
downloaded assets passed `verify_release_artifacts.py verify-release` before upload. PyPI
received the files through the trusted-publisher workflow (`publish.yml`), dispatched once per
package. PyPI's SHA-256 for every file equals the GitHub asset digest and the release manifest.
Timestamps are UTC.

| Package | Tag | GitHub release published | Publish run |
|---|---|---|---|
| `novirhiza-tether` | [v0.4.2](https://github.com/DocumentDrivenDX/tether/releases/tag/v0.4.2) | 2026-12-19T21:50:36Z | [50544204723](https://github.com/DocumentDrivenDX/tether/actions/runs/50544204723) |
| `novirhiza-tether-web-api` | [web-api-v0.4.2](https://github.com/DocumentDrivenDX/tether/releases/tag/web-api-v0.4.2) | 2026-12-19T21:50:38Z | [50544319087](https://github.com/DocumentDrivenDX/tether/actions/runs/50544319087) |
| `novirhiza-tether-web-ui` | [web-ui-v0.4.2](https://github.com/DocumentDrivenDX/tether/releases/tag/web-ui-v0.4.2) | 2026-12-19T21:50:40Z | [50544384690](https://github.com/DocumentDrivenDX/tether/actions/runs/50544384690) |
| `novirhiza-tether-databricks` | [databricks-v0.4.2](https://github.com/DocumentDrivenDX/tether/releases/tag/databricks-v0.4.2) | 2026-12-19T21:50:42Z | [50544499365](https://github.com/DocumentDrivenDX/tether/actions/runs/50544499365) |

## Files

| File | SHA-256 | PyPI upload |
|---|---|---|
| `novirhiza_tether-0.4.2-py3-none-any.whl` | `105ba80aa397c4e766f82c4e86ca56ce677ad3b3c76f8669a77d2ccf2dcb1edd` | 2026-12-19T21:52:00Z |
| `novirhiza_tether-0.4.2.tar.gz` | `882a99d3d7cfd01345983b874b9425843afce52ccb7542c5a16572b26892f5bc` | 2026-12-19T21:52:02Z |
| `novirhiza_tether_web_api-0.4.2-py3-none-any.whl` | `49e8ffd76a5a62f594d2008addf7707b61821ba56c4f483fddade3d9043957ec` | 2026-12-19T21:52:50Z |
| `novirhiza_tether_web_api-0.4.2.tar.gz` | `14a0e4aa10d8adb86e8c1e8509fb58b1ba6a45ba0ca8d89cb9026acb7d6acf55` | 2026-12-19T21:52:51Z |
| `novirhiza_tether_web_ui-0.4.2-py3-none-any.whl` | `16e147a9fb951cb8e894150076987110f021720a2f1a4a6fb59f405340b84001` | 2026-12-19T21:53:40Z |
| `novirhiza_tether_web_ui-0.4.2.tar.gz` | `4742b2dcf4e39767086790b35944f6188e51d82f731d411ca213cd60dad4d34c` | 2026-12-19T21:53:41Z |
| `novirhiza_tether_databricks-0.4.2-py3-none-any.whl` | `6e4d5453e7f12a81e0082430018dd123f1c9628bae304a58cccd660d02fe2ec0` | 2026-12-19T21:54:44Z |
| `novirhiza_tether_databricks-0.4.2.tar.gz` | `4253a5ab639509ce56f6798de685ea446040a7e8a411f08468b9fa505ae742a8` | 2026-12-19T21:54:45Z |

All four were built from a clean clone of the release commit. The core was built before `npm ci`,
as the [deployment checklist](../../05-deploy/deployment-checklist.md) says, so its source archive
includes the `client-ts`, `react` and `ui` sources again. The web UI wheel contains its browser
assets (`tether-assets.json`). Before the tags were pushed, the core wheel passed
`scripts/check_distribution.py` for the base, `openai`, `tui`, `tui-openai`, `postgres`,
`embedded-postgres` and `otel` profiles, and the four wheels were installed together from the local
files into a fresh Python 3.11 environment and imported.

## Complete gate

Source qualification: [release-042-qualification-20261219.md](release-042-qualification-20261219.md).

| Run | Ref | Platforms | Result |
|---|---|---|---|
| [Release gate 50537282298](https://github.com/DocumentDrivenDX/tether/actions/runs/50537282298) | `1fee2a9` (candidate) | Linux x86_64 and aarch64 | pass on both: 4,057 tests, 86% |
| [Release gate 50543133654](https://github.com/DocumentDrivenDX/tether/actions/runs/50543133654) | `d914160` (release commit) | Linux x86_64 and aarch64 | pass on both: 4,057 tests, 86% |
| [Release gate 50544634458](https://github.com/DocumentDrivenDX/tether/actions/runs/50544634458) | `v0.4.2` | Linux x86_64 and aarch64 | pass on both: 4,057 tests, 86%, plus fresh public-index installs |

## Fresh installs from the public index

`scripts/index_install_smoke.py 0.4.2`, run by Release gate 50544634458, installed these profiles of
`novirhiza-tether` from `https://pypi.org/simple` into new environments and imported the package:
base, `postgres`, `openai`, `tui`, `otel`. All passed on Linux x86_64 and aarch64. The JSON form lists
the resolved versions.

On macOS arm64 with Python 3.11.17, `novirhiza-tether[postgres]`, `-web-api`, `-web-ui` and
`-databricks` 0.4.2 installed together from `https://pypi.org/simple` into a fresh environment
with no cache, and all four imported. Resolved versions: `pydantic` 2.14.4, `pydantic-ai-slim`
2.62.0, `anyio` 4.16.0 and `psycopg` 3.3.10. In that environment the new audit-sink surface is
present: `SelectiveAuditSink` imports from `tether.client` and `tether.ports` as the same
runtime-checkable protocol declaring `accepts_audit`, `DeliveryStats` has `declined` and
`selection_failed`, the conformance module lists six selection checks, and
`tether.testing.telemetry.SelectingAuditSink` satisfies the protocol.

## Not covered here

- No public-index install of the companion packages ran on Linux.
- `make check` as a whole was not run on macOS for this release.
- No live model or gateway run was made for this release.
