---
ddx:
  id: deployment-checklist
  type: deployment-checklist
  activity: deploy
  status: draft
  owner: Erik LaBianca
  updated: 2026-12-25
  authoring:
    home: repo
  links:
    - id: prd
      kind: informed_by
    - id: SD-001
      kind: informed_by
    - id: TP-001
      kind: informed_by
---

# Tether 0.1 deployment checklist

## Release

- **Component**: `novirhiza-tether` distribution; `tether` import.
- **Release version**: `v0.1.0` is published as an immutable [GitHub release](https://github.com/DocumentDrivenDX/tether/releases/tag/v0.1.0), at source commit `e0996bd2c7d7453752c3441f99c8a68a97bb1043`. The [final qualification receipt](../03-test/evidence/p0-qualification-20261028.md#final-010-qualification--2026-10-29) records passing source/installed gates and current PyPI status. The recipe below remains the procedure for a future candidate; do not recreate this tag.
- **Later releases**: this checklist records only 0.1.0. Later releases keep their own receipts: 0.2.0 ([publication](../03-test/evidence/release-020-publication-20261106.md), [source qualification](../03-test/evidence/release-020-source-qualification-20261029.md)); 0.3.1 ([qualification](../03-test/evidence/release-031-qualification-20261106.md), [publication](../03-test/evidence/release-031-publication-20261108.md)); 0.3.2 ([qualification](../03-test/evidence/release-032-qualification-20261108.md), [publication](../03-test/evidence/release-032-publication-20261108.md)); 0.4.0 ([qualification](../03-test/evidence/release-040-qualification-20261215.md), [publication](../03-test/evidence/release-040-publication-20261215.md)); 0.4.1 ([qualification](../03-test/evidence/release-041-qualification-20261217.md), [publication](../03-test/evidence/release-041-publication-20261217.md)); 0.4.2 ([qualification](../03-test/evidence/release-042-qualification-20261219.md), [publication](../03-test/evidence/release-042-publication-20261219.md)). 0.3.0 has no receipt.
- **Source of truth**: one reviewed main commit, an annotated stable tag at that commit, and one immutable GitHub release holding the exact wheel, source archive, and `release-manifest.json`.
- **Publication route**: local Python 3.11 qualification and build, immutable GitHub release, then PyPI upload through the manual `publish.yml` trusted-publisher workflow (environment `pypi`). No tag or release event triggers any job.

## Before Deploy

- **Plan reviewed**: the complete TP-001 P0 gate and every selected release profile have passing evidence at the chosen source commit. Record remaining limits and versions; a passing subset does not close the release gate. Do not create a tag while any required gate is open.
- **Order of operations**: merge the no-Actions release workflow change before pushing any tag or publishing any GitHub release. `.github/workflows/checks.yml` then runs on pull requests only; the former tag-triggered candidate and release-triggered PyPI workflows are removed. Confirm the default branch has those exact trigger changes before proceeding.
- **Config is complete**: `uv.lock` is committed; Python 3.11 and the selected `uv` version are available. The GitHub repository and package name are `DocumentDrivenDX/tether` and `novirhiza-tether`. Check the PyPI name again before creating the tag; a pending trusted publisher does not reserve it.
- **Embedded binary prerequisite**: the published `embedded-postgres` extra installs the driver. Its native `pgserver-pg18==18.6.1` wheel is an explicit operator prerequisite; the checkout's hash-pinned `embedded-binaries` group supplies it for qualification. Published package metadata must contain no direct URL dependencies.
- **Access verified**: the operator can create the tag and draft GitHub release. GitHub release immutability must report `enabled: true`. Local publication uses the operator-provisioned PyPI account token in macOS Keychain, service `https://upload.pypi.org/legacy/`, account `__token__`. The local uploader reads it into memory and supplies it to Twine without printing it or placing it in a command argument or checkout file. The pending GitHub trusted-publisher binding does not authenticate this local upload. A project-scoped token can replace the account token after the project exists.

## Validation Gates

| Gate | Must Pass Before | Check |
|------|------------------|-------|
| Full P0 qualification and source identity | tag | `make check CHECK_BASE=HEAD` on the clean selected commit, plus TP-001's required installed and real-profile evidence; verify `git status --porcelain` is empty |
| Artifact identity | draft release | From the annotated `v0.1.0` tag, `uv build --no-create-gitignore --out-dir "$release_stage/dist"`; run `scripts/check_distribution.py` against the exact directory for base, `openai`, `tui`, combined `tui-openai`, `postgres`, `embedded-postgres`, and `otel`; `verify_release_artifacts.py create-manifest` must bind tag, full commit, package, version, and both file digests |
| GitHub immutability | published release | `gh api repos/DocumentDrivenDX/tether/immutable-releases` returns `enabled: true`; publish the draft only after its three assets match the local manifest |
| Released asset identity | PyPI upload | Download the published release assets into a fresh directory and run `verify_release_artifacts.py verify-release` with the same tag, commit, repository, and package; upload **those verified wheel and source archive files**, never a rebuild |
| PyPI result | support claim | Compare PyPI's reported SHA-256 for both files to the manifest, then install the published distribution in a fresh Python 3.11 environment and run the selected smoke journeys |

## Rollout Stages

| Stage | Deploy Action | Exit Condition |
|-------|---------------|----------------|
| Local candidate | Qualify the selected commit, create its annotated stable tag locally, build once, check all selected extras, and generate the manifest | Every P0 gate passes and wheel/source archive metadata says `novirhiza-tether` at the tag's version |
| GitHub release | Push the tag only after automatic tag/release workflows are absent from main; create a draft release with the exact three assets, inspect it, then publish it | The release is immutable, non-prerelease, and `verify-release` accepts fresh downloads and GitHub asset digests |
| PyPI | Dispatch `publish.yml` with the release tag; it re-verifies the published assets and uploads only the verified wheel and source archive | Both published file hashes match the manifest and a clean Python 3.11 install passes the release smoke |

After the P0 decision and workflow-trigger change are complete, the operator uses this sequence from a clean checkout of the selected main commit. Stop on any failed command; use a fresh staging directory for each candidate.

```sh
release_tag=v0.1.0
source_commit=$(git rev-parse HEAD)
release_stage=$(mktemp -d)
test -z "$(git status --porcelain)"
make check CHECK_BASE=HEAD
git tag -a "$release_tag" "$source_commit" -m "Tether $release_tag"
uv build --no-create-gitignore --out-dir "$release_stage/dist"
for profile in base openai tui tui-openai postgres embedded-postgres otel; do
  if [ "$profile" = base ]; then
    uv run --locked python scripts/check_distribution.py "$release_stage/dist"
  else
    uv run --locked python scripts/check_distribution.py "$release_stage/dist" "$profile"
  fi
done
uv run --locked python scripts/verify_release_artifacts.py create-manifest \
  --dist-dir "$release_stage/dist" --output "$release_stage/dist/release-manifest.json" \
  --tag "$release_tag" --repository DocumentDrivenDX/tether \
  --source-commit "$source_commit" --package novirhiza-tether
```

Build the core before any `npm ci` in the checkout. With `node_modules` present, its source archive
leaves out the browser package sources; the wheel is the same.

The companion packages build the same way, each from `packages/<component>` into its own
directory with its own tag and manifest. Git does not hold the web UI's browser assets, so build
them in the same checkout before that wheel; without them the build succeeds and the wheel cannot
serve the UI:

```sh
npx -y npm@11.20.0 ci --ignore-scripts
npx -y npm@11.20.0 run build
uv build --no-create-gitignore --out-dir "$release_stage/web-ui" packages/web-ui
unzip -l "$release_stage"/web-ui/*.whl | grep tether-assets.json
```

The `--no-create-gitignore` build option keeps the staging directory limited to distributions; the strict manifest verifier rejects unrelated files.

Push the tag only after confirming the main branch has no automatic tag or release workflow. Create a draft GitHub release with the three staged assets, inspect its tag and files, then publish it. The following commands continue the same shell session and variables used above:

```sh
git push origin "$release_tag"
gh release create "$release_tag" --verify-tag --draft \
  --title "Tether $release_tag" "$release_stage/dist/"*
# Inspect the draft's tag and three asset names before publishing.
gh release edit "$release_tag" --draft=false
verified_stage=$(mktemp -d)
mkdir "$verified_stage/dist"
gh release download "$release_tag" --dir "$verified_stage/dist"
gh api "repos/DocumentDrivenDX/tether/releases/tags/$release_tag" > "$verified_stage/release.json"
uv run --locked python scripts/verify_release_artifacts.py verify-release \
  --release-json "$verified_stage/release.json" --dist-dir "$verified_stage/dist" \
  --tag "$release_tag" --repository DocumentDrivenDX/tether \
  --source-commit "$source_commit" --package novirhiza-tether
# Then dispatch .github/workflows/publish.yml with the same tag.
```

Compare both PyPI file SHA-256 values with `release-manifest.json` and perform the fresh Python 3.11 install smoke before claiming support. Do not put the token in a shell command, transcript, or file in the checkout.

## Rollback

**Before PyPI upload**: stop, retain the candidate evidence, and leave the release unpublished or record why an immutable published release has no PyPI upload. Correct the source and choose a new version if the tagged contents must change.

**After PyPI upload**: PyPI will not accept replacement files under the same filename. If a released version is broken, yank it with a reason and release a corrected new version; never overwrite the tag, GitHub assets, or PyPI files. If only one distribution file uploaded, verify its PyPI hash against the manifest before retrying the missing file from the same verified release assets.
