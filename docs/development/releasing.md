# Releases and CI

Releases are automated with **release-please**. You do not tag or publish by hand.

## The release flow

```mermaid
flowchart LR
    A[PR merged to main<br/>Conventional Commit title] --> B[release-please updates<br/>the release PR]
    B --> C{maintainer merges<br/>the release PR}
    C --> D[tag scenshop-vX.Y.Z<br/>GitHub Release]
    D --> E[publish-images<br/>GHCR cpu + cuda]
    D --> F[publish-assets<br/>wheel, sdist, checksums,<br/>openapi.json, PyPI]
    D --> G[publish-bundles<br/>macOS, Linux, Windows]
```

1. Merge normal PRs to `main`. Each squash commit title is a Conventional Commit: `feat:` bumps the minor
   version (and `fix:` the patch), `!` or a `BREAKING CHANGE:` footer bumps the major.
2. release-please keeps one open PR called `chore(main): release scenshop X.Y.Z` with the changelog and the
   version bump in `pyproject.toml` and `.release-please-manifest.json`.
3. When you want to release, **merge that PR** (it is a bot PR, so the required check may be waiting; a
   maintainer merges it with the admin override once the release-please run on the latest `main` commit has
   finished). That creates the tag and the GitHub Release.
4. The same workflow then publishes everything from the tag.

## What gets published

| Output | Where | Notes |
|---|---|---|
| wheel and sdist, `SHA256SUMS`, `openapi.json` | the GitHub Release | build provenance attested |
| the package | **PyPI** | Trusted Publishing (OIDC, no token); controlled by the repository variable `PUBLISH_PYPI` |
| `ghcr.io/sabadia/scenshop:<version>`, `:latest` | GHCR | CPU, amd64 and arm64 |
| `ghcr.io/sabadia/scenshop:<version>-cuda`, `:cuda` | GHCR | NVIDIA, amd64 |
| standalone bundles | the GitHub Release | PyInstaller, macOS arm64, Linux x64, Windows x64; models download on first run |
| this documentation | GitHub Pages | built from `main` by the Docs workflow (deployed when the repository variable `DEPLOY_DOCS` is `true`) |

Every image is signed with cosign (keyless) and has an SBOM and provenance; wheels, bundles and images are
attested with GitHub's build provenance.

## Known behaviours

- **PyPI attestations.** PyPI's Trusted Publisher is registered for the `release-assets.yml` workflow. When
  that workflow is called from `release-please.yml` the OIDC identity is the caller, which PyPI rejects for
  PEP 740 attestations, so that step publishes with `attestations: false`. The GitHub attestations still
  cover the same files.
- **Sigstore hiccups.** A provenance or signing step can fail with `error creating tlog entry (500)`. It is
  the transparency log being briefly unavailable: re-run the failed jobs.
- **Bot PR checks.** Workflows triggered by the release bot can show as `action_required`; this is harmless
  and the release PR is merged by a maintainer.
- **Re-publishing.** `release-assets.yml` can be run by hand (`workflow_dispatch`) with a tag to attach
  assets or publish to PyPI again.

## Continuous integration

| Workflow | When | What |
|---|---|---|
| `ci.yml` | every PR and push to `main` | lint, types, architecture; tests on Linux, macOS and Windows (Python 3.12 and 3.13) with a coverage gate; wheel and sdist build; Dart client generation; Docker image build and smoke test; PR title and intentline checks; secret scan. The required check **CI OK** passes only if all of them pass or are skipped |
| `docker-check.yml` | PRs that change the Dockerfiles, `pyproject.toml` or `uv.lock` | builds the CPU and CUDA images without pushing; the CUDA build fails if its ONNX Runtime lacks the CUDA provider |
| `codeql.yml` | pushes to `main`, PRs, and weekly | code scanning |
| `dependency-review.yml` | PRs | dependency review |
| `nightly.yml` | daily 03:17 UTC | the real-model dubbing benchmark and the soak test |
| `docs.yml` | pushes to `main` and PRs | builds with `--strict`; deploys to Pages when `DEPLOY_DOCS` is `true` |
| `release-please.yml` and its callees | `main` | the flow above |

Dependabot keeps the `uv`, GitHub Actions and Docker dependencies up to date in weekly groups.

## Versioning

Semantic versioning, with the API contract described in [Stability](../stability.md). After 1.0 a breaking
change to the API, the CLI options or the report format needs a major version.
