# Contributing

Thanks for helping. The short version is in `CONTRIBUTING.md` at the repository root; this page adds the
reasoning and the day-to-day commands.

## Set up

```sh
git clone https://github.com/sabadia/scenshop && cd scenshop
uv sync --all-groups
make setup            # installs the pre-commit hooks
make check            # lint, types, architecture, tests
```

Needs Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and `ffmpeg` (with the `rubberband` filter if
you want to test high-quality stretching). Add extras only for the providers you work on, for example
`uv sync --extra local-tts`.

## Make targets

| Target | Does |
|---|---|
| `make lint` / `make fmt` | ruff check and format |
| `make type` | `ty` type check |
| `make arch` | import-linter layer contracts |
| `make test` | unit tests (no real ffmpeg, no models, no network) |
| `make test-int` | integration tests with real ffmpeg on tiny generated files |
| `make cov` | tests with a coverage report (CI requires at least 85%) |
| `make check` | lint, type, arch and test |
| `make openapi` | regenerate `openapi.json` after an API change |
| `make dart-client` | generate and type-check the Dart client from `openapi.json` |
| `make bench LABEL=name` | the real-model dubbing benchmark |
| `make build` | build the wheel and sdist |

## Workflow

1. **Start from an issue** on the "Scenshop Backend" project. One issue, one branch, one pull request.
2. **Branch** from `main`: `feat/<issue>-slug`, `fix/...`, `chore/...`, `docs/...`, `ci/...`.
3. **Commit** with [Conventional Commits](https://www.conventionalcommits.org). The PR title must follow
   the same format; PRs are **squash-merged** and the title becomes the changelog line.
4. **Record intent** for any change of 30 or more lines, or any feature or fix:
   `intentline capture --goal "why this exists" --file <path> --pending`, commit the record, and leave it
   a draft. A human affirms it.
5. **Open the PR** from the template, with `Closes #N`. The required check is **CI OK**, which waits for
   every CI job.

## Rules that are checked

- **Architecture:** `make arch`. A new import that crosses a layer fails.
- **Contract:** if you change an endpoint or a schema, run `make openapi` and commit the new
  `openapi.json`; a test fails when it drifts, and CI compiles a generated Dart client.
- **Privacy:** never log, trace, or put in an error message any transcript or translation text, audio or
  frames. Log ids, durations, counts and provider names. New code that touches errors or telemetry needs a
  test in the style of `tests/api/test_telemetry_privacy.py`.
- **Fixtures:** synthetic only (generated tones, `say` or `espeak` speech, CC0 clips). Never commit real or
  explicit media, or transcripts of it.
- **Licences:** default models must be commercially usable ([ADR 0002](../adr/0002-model-licensing-policy.md)).
  GPL tools (Rubber Band) run as separate processes and are never linked.

## Documentation

The docs are Markdown in `docs/`, built with [Zensical](https://zensical.org) and configured in
`zensical.toml` (navigation, theme, Markdown extensions). The CLI and API reference pages
(`docs/reference/cli.md`, `docs/reference/api.md`) and `docs/openapi.json` are generated from the code by
`scripts/gen_docs_reference.py`, are git-ignored, and must never be edited by hand. Zensical has no
`gen-files` plugin, so the generator is run explicitly before the build. To preview and to check links:

```sh
make docs-serve    # generate the reference pages, then live preview
make docs          # generate, then build strictly into ./site
```

The build is `strict`: a broken link or a page missing from the navigation fails the Docs workflow. When you
add a page, add it to `nav` in `zensical.toml`.

## Security and conduct

Report vulnerabilities privately as described in `SECURITY.md`. Be kind in issues and reviews.
