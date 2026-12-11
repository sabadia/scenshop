# Testing

```sh
make test          # unit tests: fast, no real ffmpeg, no models, no network
make test-int      # integration: real ffmpeg on tiny generated files
make cov           # everything except e2e, with a coverage report (CI gate: 85%)
```

## Markers

| Marker | Needs | Runs in |
|---|---|---|
| (none) | nothing: fake providers and in-memory stores | every CI run, on Linux, macOS and Windows, Python 3.12 and 3.13 |
| `integration` | real `ffmpeg` and `ffprobe` | every CI run |
| `models` / opt-in | real model weights; set `SCENSHOP_MODEL_TESTS=1` (some also `SCENSHOP_KOKORO_MODEL_DIR`) | by hand, and the nightly benchmark |
| `e2e` | real models and or network | nightly only |

Markers are strict: an unknown marker is an error, and warnings are turned into errors, so a deprecation in
a dependency fails the build visibly rather than silently.

## Fake providers

`scenshop.adapters.fakes` has deterministic stand-ins for every stage: speech recognition that returns a
scripted transcript, a translator, a synthesizer that writes a tone of a length proportional to the text,
a separator and a diarizer. With `SCENSHOP_FAKE_PROVIDERS=1` (or `fake_providers=True`) the whole
application runs on them, which is how the API tests, the CLI tests, the CI Docker smoke test and the soak
test work without a model or a key.

Use them when testing anything above the adapter layer. Test adapters against the vendor's behaviour
with the vendor client stubbed (`httpx.MockTransport` for cloud providers, a fake module for local ones).

## What is covered where

| Folder | Covers |
|---|---|
| `tests/domain`, `tests/config`, `tests/hardware` | models, settings precedence, selection rules per hardware |
| `tests/engine` | the planner, each stage, the fitting algorithm (with property-based tests: no overlap, drift bounded), cloning flow, the whole pipeline with fakes and with real ffmpeg |
| `tests/adapters` | each vendor adapter against a stub; ffmpeg operations on generated audio |
| `tests/services` | job manager (cancel, resume, interrupted recovery), the SQLite store, retention, media registry, voices |
| `tests/api` | every endpoint through `httpx.ASGITransport`, SSE replay, upload limits, auth, problem+json, and the telemetry privacy tests |
| `tests/cli` | commands through Typer's `CliRunner` |
| `tests/observability` | span and exception sanitising |
| `tests/snapshots` + `openapi.json` | JSON snapshots; the OpenAPI document must equal the committed file |

Snapshots: `UPDATE_SNAPSHOTS=1 uv run pytest tests/...` rewrites them; read the diff before committing.

## Privacy tests

A feature that touches errors, logs or telemetry needs a test that **feeds a recognisable secret string
through the failure path and asserts it appears nowhere** (response body, log records, spans, report). The
existing tests also use *mutation checks*: temporarily break the protection and confirm the test fails.
Do the same for new protections, otherwise a test can pass for the wrong reason.

## Property tests

`hypothesis` is used where invariants matter more than examples, for instance that fitted clips never
overlap and that drift stays within bounds. Keep generated inputs small so the suite stays fast.

## Benchmarks and the soak test

- `make bench LABEL=my-machine` runs the real pipeline on a generated 20-second clip and writes a report to
  `docs/benchmarks/`; it exits non-zero when drift, loudness or background targets are missed. CI runs it
  nightly on a CPU runner.
- `scripts/soak.py` drives many concurrent jobs with random cancels and checks for leaks (threads, file
  descriptors, memory, leftover processes). See [Soak testing](../soak.md).
- `scripts/docker_smoke.py` is the container smoke test used by CI.

## Writing a good test here

- Assert behaviour that a user would see (state, error code, artifact, event order), not internals.
- Use `tmp_path` and a temporary data directory: tests must never touch the real one.
- Keep media synthetic and tiny; never commit real recordings.
- If the test needs real ffmpeg, mark it `integration`.
