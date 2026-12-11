# Contributing

## Setup
```sh
uv sync --all-groups
make setup        # installs pre-commit hooks
intentline install-hooks --check
make check        # lint, types, architecture, tests
```
Requires Python 3.12+, [uv](https://docs.astral.sh/uv/) and `ffmpeg` (with `rubberband` if you want high-quality time-stretching).

## Workflow
1. Every change starts from a GitHub issue on the **Scenshop Backend** project.
2. Branch from `main`: `feat/<issue>-slug`, `fix/…`, `chore/…`, `docs/…`, `ci/…`, `spike/…`.
3. Commit with [Conventional Commits](https://www.conventionalcommits.org). The PR title must also be one; PRs are squash-merged.
4. For any change of 30+ lines (or any feature/fix) capture an
   [intentline](https://pypi.org/project/intentline/) record:
   `intentline capture --goal "why this change exists" --file <path> --pending`.
   Commit the record; the hook adds the `Intentline-Id` trailer. Records stay
   **draft** until a human runs `intentline affirm <id>`.
5. Open a PR using the template and link the issue with `Closes #N`. CI must be green.

## Architecture rules (enforced by `lint-imports`)
`domain ← ports ← engine ← services ← interfaces`. Adapters depend only on
`domain` and `ports`; core and interfaces never import adapters directly.

## Tests and fixtures
- Use fake providers for pipeline tests; real models only in `e2e` (nightly).
- Fixtures must be synthetic (generated tones, TTS, CC0 clips). **Never commit
  real or explicit media**, or transcripts of it.

## Privacy rule
Never log or trace transcript text, translations, audio or frames. Log metadata
(ids, durations, counts, provider names, costs) only.
