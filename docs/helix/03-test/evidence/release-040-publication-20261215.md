# 0.4.0 publication receipt (recorded 2026-12-15)

Machine-readable form: [release-040-publication-20261215.json](release-040-publication-20261215.json).

All four 0.4.0 packages come from one source commit, `9f536d7933e3675ec88028fff3b3ee67c6116527` (merge of
pull request 111). Each annotated tag points at it. Each GitHub release is immutable, and its
downloaded assets passed `verify_release_artifacts.py verify-release` before upload. PyPI
received the files through the trusted-publisher workflow (`publish.yml`), dispatched once per
package. PyPI's SHA-256 for every file equals the GitHub asset digest and the release manifest.
Timestamps are UTC; it was the evening of 2026-12-15 local time.

| Package | Tag | GitHub release published | Publish run |
|---|---|---|---|
| `novirhiza-tether` | [v0.4.0](https://github.com/DocumentDrivenDX/tether/releases/tag/v0.4.0) | 2026-12-16T01:03:58Z | [49689371320](https://github.com/DocumentDrivenDX/tether/actions/runs/49689371320) |
| `novirhiza-tether-web-api` | [web-api-v0.4.0](https://github.com/DocumentDrivenDX/tether/releases/tag/web-api-v0.4.0) | 2026-12-16T01:03:59Z | [49689568633](https://github.com/DocumentDrivenDX/tether/actions/runs/49689568633) |
| `novirhiza-tether-web-ui` | [web-ui-v0.4.0](https://github.com/DocumentDrivenDX/tether/releases/tag/web-ui-v0.4.0) | 2026-12-16T01:04:01Z | [49689791105](https://github.com/DocumentDrivenDX/tether/actions/runs/49689791105) |
| `novirhiza-tether-databricks` | [databricks-v0.4.0](https://github.com/DocumentDrivenDX/tether/releases/tag/databricks-v0.4.0) | 2026-12-16T01:04:02Z | [49690106662](https://github.com/DocumentDrivenDX/tether/actions/runs/49690106662) |

## Files

| File | SHA-256 | PyPI upload |
|---|---|---|
| `novirhiza_tether-0.4.0-py3-none-any.whl` | `d1ff2885a303ab6ec1e351dcca9b6e9f80a90450df9c32a6343a6bafecc6e838` | 2026-12-16T01:05:07Z |
| `novirhiza_tether-0.4.0.tar.gz` | `6583bb2b63f0487a2f8ada258d47a3cdb08821c9315ad81691231e8e601f26f5` | 2026-12-16T01:05:08Z |
| `novirhiza_tether_web_api-0.4.0-py3-none-any.whl` | `c4c9203c020f3b05c70e72e674700edce64b6cd1002f7ac3b2a24eb24055ce38` | 2026-12-16T01:06:18Z |
| `novirhiza_tether_web_api-0.4.0.tar.gz` | `518f7fff5725e72312a9818fa86f3555f450090a75e4c822675e61d3097b5f9d` | 2026-12-16T01:06:20Z |
| `novirhiza_tether_web_ui-0.4.0-py3-none-any.whl` | `ca93487e619de4a60f21d12acff211bb7704639696b599da126b8a2bec2f3cc8` | 2026-12-16T01:09:00Z |
| `novirhiza_tether_web_ui-0.4.0.tar.gz` | `53ab71a397664c3214994c96d794f81740e6c735a1e4247fddcd39db7f0b6e5f` | 2026-12-16T01:09:01Z |
| `novirhiza_tether_databricks-0.4.0-py3-none-any.whl` | `173d2497cc957a66b4d51d2537439fd955ab8076dcec65a1f125112642299462` | 2026-12-16T01:10:53Z |
| `novirhiza_tether_databricks-0.4.0.tar.gz` | `0479d6fe706be4349504d455fe0560a955312aa66c8e474fc40758a9114c76d3` | 2026-12-16T01:10:53Z |

Before the tags were pushed, the core wheel passed `scripts/check_distribution.py` for the base,
`openai`, `tui`, `tui-openai`, `postgres`, `embedded-postgres` and `otel` profiles, and the four
wheels were installed together from the local files into a fresh Python 3.11 environment and
imported.

The web-ui package was built twice locally. The first build lacked the browser assets, which git
does not hold, and was discarded before any tag was pushed. The published wheel carries them, and
they are identical to those in 0.3.2. The
[deployment checklist](../../05-deploy/deployment-checklist.md) now has the step.

## Complete gate

Source qualification: [release-040-qualification-20261215.md](release-040-qualification-20261215.md).

| Run | Ref | Platforms | Result |
|---|---|---|---|
| [Release gate 49682305912](https://github.com/DocumentDrivenDX/tether/actions/runs/49682305912) | `7e9f995` (candidate) | Linux x86_64 and aarch64 | pass on both: 3,974 tests, 86% |
| [Release gate 49686270586](https://github.com/DocumentDrivenDX/tether/actions/runs/49686270586) | `9f536d7` (release commit) | Linux x86_64 and aarch64 | pass on both: 3,974 tests, 86% |
| [Release gate 49690409744](https://github.com/DocumentDrivenDX/tether/actions/runs/49690409744) | `v0.4.0` | Linux x86_64 and aarch64 | pass on both: 3,974 tests, 86%, plus fresh public-index installs |

The owner accepted the two runs on the release commit in place of a local `make check`.

## Fresh installs from the public index

`scripts/index_install_smoke.py 0.4.0`, run by Release gate 49690409744, installed these profiles of
`novirhiza-tether` from `https://pypi.org/simple` into new environments and imported the package:
base, `postgres`, `openai`, `tui`, `otel`. All passed on Linux x86_64 and aarch64. The JSON form lists the resolved versions.

On macOS arm64 with Python 3.11.17, `novirhiza-tether[postgres]`, `-web-api`, `-web-ui` and
`-databricks` 0.4.0 installed together from `https://pypi.org/simple` into a fresh environment
with no cache, and all four imported. Resolved versions: `pydantic` 2.14.4, `pydantic-ai-slim`
2.62.0, `anyio` 4.16.0 and `psycopg` 3.3.10.

## Not covered here

- No public-index install of the companion packages ran on Linux.
- `make check` as a whole was not run on macOS for this release.
- No live model or gateway run was made for this release.
