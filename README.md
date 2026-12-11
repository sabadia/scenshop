<div align="center">

# Scenshop

**Dub any video or audio file into another language, or just translate its subtitles.**
Local models, optional low-cost cloud providers, one engine behind a CLI and a REST API.

[![CI](https://github.com/sabadia/scenshop/actions/workflows/ci.yml/badge.svg)](https://github.com/sabadia/scenshop/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/scenshop)](https://pypi.org/project/scenshop/)
[![Python](https://img.shields.io/pypi/pyversions/scenshop)](https://pypi.org/project/scenshop/)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE.txt)
[![Docs](https://img.shields.io/badge/docs-sabadia.github.io%2Fscenshop-informational)](https://sabadia.github.io/scenshop/)

[Install](#install) · [Quick start](#quick-start) · [CLI](#command-line) · [REST API](#rest-api) ·
[Providers](#providers) · [Configuration](#configuration) · [GPU](#gpu-and-hardware) ·
[Privacy](#privacy-and-content-policy) · [Troubleshooting](#troubleshooting) · [Docs](https://sabadia.github.io/scenshop/)

</div>

---

## What it does

Give Scenshop a video or audio file. It detects the spoken language, asks you to confirm it, and
produces any of:

| Output | What you get |
|---|---|
| **Translated subtitles** | `talk.es.srt` and/or `talk.es.vtt`, line-broken (42 characters, 2 lines per cue), optionally embedded as a soft subtitle track |
| **Dubbed audio** | `talk.es.dub.m4a`: the translated speech in a synthetic voice per speaker, laid over the original music and effects, loudness-normalised |
| **Dubbed video** | the input video with the dub added as the default audio track (the original stays as a second track unless you replace it) |
| **A report** | `talk.report.json`: stage timings, token and character usage, sync drift and provider choices. Never any dialogue text |

It runs on your own machine, in a container, or behind an API for an app to call. Local models do
the heavy lifting where they can; cheap cloud providers fill the gaps when you want speed or have no
GPU. You decide which, per job.

### Highlights

- **One engine, two front ends.** The same core powers `scenshop` (a Typer and Rich command line with
  live progress) and `scenshop serve` (a FastAPI server with server-sent progress, job ids,
  cancellation and an OpenAPI 3.1 contract).
- **Hybrid by design.** Whisper-family speech recognition, Kokoro voices, pyannote
  speaker detection and BS-Roformer stem separation run locally. Groq, ElevenLabs, Claude, Gemini and
  any OpenAI-compatible gateway are optional.
- **Hardware aware.** It probes NVIDIA CUDA, Apple MPS and MLX, and the ffmpeg encoders at run time,
  and falls back to the CPU. `scenshop doctor` shows what it found and what a job would use.
- **Sync that sounds natural.** Translation is length-budgeted per line, each clip is fitted into its
  slot with a gentle speed change (at most 18%), and a clip is never allowed to run into the next one.
- **Cost aware.** A preflight estimate is shown before anything is spent; `--max-cost` stops a job at
  your limit.
- **Private by construction.** Transcript text, translations, audio and frames never reach logs,
  telemetry, error messages or the report. Finished jobs are deleted after a retention period.
- **Adult-content aware.** Jobs carry a content rating. Explicit material is only sent to providers
  cleared for it, which by default means local ones, and nothing is silently dropped or reworded.
- **Voice cloning, strictly opt-in.** Requires explicit consent, is refused for adult-rated jobs, and
  the cloned voices are deleted when the job ends, with an audit trail.
- **Resumable and editable.** Every stage checkpoints. A crashed or cancelled job resumes where it
  stopped, and you can fix a translated line and render again without redoing recognition.
- **Production ready.** Signed multi-arch Docker images (CPU and CUDA), standalone bundles, a stable
  API policy, a soak test, a security review and Logfire observability.

> [!IMPORTANT]
> Use Scenshop only with media you have the right to process, and only with **lawful content
> involving consenting adults**. Never use it with material depicting minors or non-consensual acts.
> See [Acceptable use](#acceptable-use).

## How it works

```mermaid
flowchart LR
    A[Probe + extract audio] --> B[Detect language]
    B -->|you confirm| C[Separate vocals / background]
    C --> D[Transcribe + word timestamps]
    D --> E[Diarize speakers]
    E --> F[Segment into dub units]
    F --> G[Translate with length budgets]
    G --> H[Subtitles SRT/VTT]
    G --> I[Synthesize voices]
    I --> J[Fit into time slots]
    J --> K[Mix + loudness]
    K --> L[Mux into video / m4a]
```

A job runs only the stages its outputs need: subtitles skip separation, synthesis, fitting and
mixing. Every stage writes a checkpoint, so `scenshop jobs resume` continues from the last good one
and `scenshop jobs rerender` repeats only subtitles, synthesis, fitting, mixing and muxing after you edit a line.

The 13 stages are `probe`, `extract_audio`, `detect_language`, `separate`, `transcribe`, `diarize`,
`segment`, `translate`, `subtitles`, `synthesize`, `fit`, `mix` and `mux`.

## Install

You need **Python 3.12 or newer** and **ffmpeg** on your `PATH` (the Docker images include both).
`rubberband` is optional and gives better time-stretching.

### pip or uv (recommended)

```sh
uv tool install scenshop            # or: pip install scenshop
scenshop --version
scenshop doctor                     # hardware, tools and which keys are set
```

Heavy features are extras, so a small install stays small:

| Extra | Adds |
|---|---|
| `local-stt` | faster-whisper speech recognition (CPU and CUDA) |
| `mlx` | mlx-whisper for Apple silicon |
| `local-mt` | local machine translation (CTranslate2 and MADLAD-400) |
| `local-tts` | Kokoro text to speech (8 languages) |
| `separation` | vocal and background separation (BS-Roformer) |
| `diarization` | speaker detection with pyannote (needs a Hugging Face token) |

```sh
uv tool install "scenshop[local-stt,local-tts,separation,diarization]"
scenshop models pull kokoro         # download model files ahead of time
```

### Docker

```sh
docker run -p 8765:8765 -v scenshop-data:/data \
  -e SCENSHOP_API__API_KEY=change-me ghcr.io/sabadia/scenshop:latest
```

Tags: `<version>` and `latest` (CPU, amd64 and arm64), `<version>-cuda` and `cuda` (NVIDIA GPUs,
amd64). The CPU image is small and carries the cloud providers only (Groq, ElevenLabs, Anthropic, Google,
OpenAI-compatible), no local models; the CUDA image carries the full local stack. Images run as a
non-root user, keep data in `/data`, and are signed with cosign and attested. For the GPU image see
[GPU and hardware](#gpu-and-hardware) and the [Docker guide](docs/guides/docker-gpu.md).

### Standalone bundle

Each [GitHub release](https://github.com/sabadia/scenshop/releases) has
`scenshop-<version>-<platform>.zip` for Linux x64, macOS arm64 and Windows x64. Unzip and run
`scenshop`. A bundle holds the CLI, the REST API and the cloud providers, but not the heavy
local-model packages: use pip or Docker for local dubbing. Bundles are not code signed; on macOS clear
quarantine with `xattr -dr com.apple.quarantine scenshop`.

### From source

```sh
git clone https://github.com/sabadia/scenshop && cd scenshop
uv sync --all-groups
uv run scenshop --version
```

### Verify a download

Releases include `SHA256SUMS` and build provenance:
`sha256sum -c SHA256SUMS` and `gh attestation verify <file> --repo sabadia/scenshop`.

## Quick start

### 1. Translated subtitles in a minute

```sh
uv tool install "scenshop[local-stt]"
export GROQ_API_KEY=...             # or ANTHROPIC_API_KEY, GOOGLE_API_KEY, OPENAI_API_KEY, or run Ollama

scenshop inspect talk.mp4 --detect          # streams, duration, language and confidence
scenshop dub talk.mp4 --subs --to es        # confirm the language, get talk.es.srt and a soft-sub track
```

### 2. A dubbed audio track

```sh
uv tool install "scenshop[local-stt,local-tts,separation]"
scenshop dub talk.mp4 --audio --to es --yes
```

The dub becomes the first (default) audio track of the output, tagged with its language, and the
original audio stays as a second track. Pass `--replace-original` to drop it.

### 3. Subtitles and dub together, with a cost cap

```sh
scenshop dub talk.mp4 --audio --subs --to fr --yes --subs-format srt,vtt --max-cost 0.50
```

### 4. Try the API without any model or key

```sh
SCENSHOP_FAKE_PROVIDERS=true scenshop serve        # http://127.0.0.1:8765, docs at /docs
```

Fake providers are deterministic test doubles, so you can build a client against the real contract
before any models are installed.

## Command line

```text
scenshop [-v|-vv] <command>

  doctor      hardware, provider availability and what a job would use   [--json] [--bundle FILE]
  inspect     container and stream details of a file                     [--json] [--detect]
  dub         dub and/or translate a file                                (see below)
  serve       start the REST API                                         [--host] [--port] [--api-key]
  jobs        ls | show | cancel | resume | transcript | edit | rerender | purge
  models      ls | pull | rm
```

### `scenshop dub`

| Option | Meaning |
|---|---|
| `--audio / --no-audio` | produce a dubbed audio track |
| `--subs / --no-subs` | produce translated subtitles |
| `--to LANG` | target language code (default `en`) |
| `--from LANG` | source language, or `auto` (default) |
| `-y, --yes` | accept the detected language without asking |
| `--keep-original / --replace-original` | keep the original audio beside the dub (default) or drop it |
| `--subs-format srt,vtt` | subtitle formats (default `srt`) |
| `--embed / --no-embed` | add subtitles to the output video as a soft track (default on) |
| `--source-subs` | also write subtitles in the source language |
| `--glossary "term=translation"` | required rendering of a term, repeatable |
| `--adult` | mark the content as adult: only providers cleared for explicit content are used |
| `--profile hybrid\|local\|cloud` | where work may run (see [Providers](#providers)) |
| `--stt`, `--translator`, `--tts` | force a provider for a stage |
| `--voice ID` | use one voice for every speaker |
| `--clone-voice --i-have-consent` | clone each speaker's own voice (never for adult jobs) |
| `--separation / --no-separation` | keep the original music and effects under the dub (slow on CPU) |
| `--diarization / --no-diarization` | give each speaker their own voice |
| `--max-cost USD` | abort if the estimate exceeds this |
| `-o, --output DIR` | output directory (default: next to the input) |

### Fix a line and render again

```sh
scenshop jobs transcript <job>              # translated lines, with ids
scenshop jobs edit <job> 3="better wording"
scenshop jobs rerender <job> --voice <voice-id>
```

Only subtitles, synthesis, fitting, mixing and muxing run again. Recognition, separation and
translation are reused.

### Housekeeping

```sh
scenshop jobs ls --state failed             # recent jobs, newest first
scenshop jobs show <job>                    # one job in detail (an id prefix is enough)
scenshop jobs resume <job>                  # continue an interrupted, failed or cancelled job
scenshop jobs purge --older-than 7d --dry-run
scenshop models ls                          # what is on disk and what is missing
scenshop models pull faster-whisper         # also: kokoro, audio-separator
scenshop doctor --bundle diag.zip           # diagnostics for a bug report: no media
```

The full option reference is in the [CLI reference](https://sabadia.github.io/scenshop/reference/cli/).

## REST API

```sh
scenshop serve                                   # http://127.0.0.1:8765, interactive docs at /docs
SCENSHOP_API__API_KEY=secret scenshop serve --host 0.0.0.0
```

The server listens on loopback by default and **refuses to listen on any other interface without an
API key**, sent as `X-API-Key`.

```sh
# 1. upload, 2. create a job, 3. follow it, 4. download
MEDIA=$(curl -s -H "X-API-Key: $KEY" -F file=@talk.mp4 localhost:8765/v1/media | jq -r .id)
JOB=$(curl -s -H "X-API-Key: $KEY" -H 'content-type: application/json' localhost:8765/v1/jobs \
  -d "{\"media_id\":\"$MEDIA\",\"outputs\":{\"subtitles\":true,\"dub_audio\":true},\"target_lang\":\"es\",\"auto_confirm\":true}" \
  | jq -r .id)
curl -N -H "X-API-Key: $KEY" localhost:8765/v1/jobs/$JOB/events        # server-sent events
curl -s -H "X-API-Key: $KEY" localhost:8765/v1/jobs/$JOB | jq '.state, .artifacts[].url'
```

| Method and path | Purpose |
|---|---|
| `GET /v1/health` | liveness (no authentication) |
| `GET /v1/system` | hardware, providers and what a job would use |
| `GET /v1/languages`, `GET /v1/voices` | catalogues for pickers |
| `POST /v1/media`, `POST /v1/media:register` | upload a file, or reference one already on the server |
| `GET`/`DELETE /v1/media/{id}`, `POST /v1/media/{id}/inspect` | describe, forget, probe and detect language |
| `POST /v1/jobs`, `GET /v1/jobs`, `GET`/`DELETE /v1/jobs/{id}` | create, list, get, delete |
| `GET /v1/jobs/{id}/events` | server-sent progress events, resume with `Last-Event-ID` |
| `POST /v1/jobs/{id}/confirm`, `/cancel`, `/resume` | job lifecycle |
| `GET`/`PUT /v1/jobs/{id}/transcript`, `POST /v1/jobs/{id}/rerender` | edit translated lines and render again |
| `GET /v1/jobs/{id}/artifacts/{artifact_id}` | download an output (Range requests supported) |

Job states are `queued`, `probing`, `awaiting_confirmation`, `running`, `succeeded`, `failed`,
`cancelled` and `interrupted` (set on restart; resume it). Errors are
`application/problem+json` with a stable `code` such as `job_state_conflict` or `upload_too_large`,
and they never echo your input back. The contract is committed as [`openapi.json`](openapi.json), and
CI proves a Dart client can be generated from it and compiles. Details are in the
[REST API guide](https://sabadia.github.io/scenshop/api/).

## Providers

Every stage has several implementations. Scenshop ranks the candidates for the job's profile,
hardware, language, content rating and the keys you have, and uses the first one that is allowed and
available. `scenshop doctor` prints the result and why each other provider was skipped.

| Stage | Local | Cloud (optional) |
|---|---|---|
| Speech to text | faster-whisper, mlx-whisper (Apple), WhisperX (CUDA, if you install it) | Groq Whisper (about $0.04/h) |
| Speakers | pyannote community-1 (gated Hugging Face weights) | none |
| Vocal / background split | audio-separator (BS-Roformer) | none |
| Translation | Ollama (any local model), MADLAD-400 | Claude Haiku, Gemini Flash-Lite, OpenAI or any OpenAI-compatible gateway |
| Text to speech | Kokoro (en, es, fr, hi, it, ja, pt, zh) | ElevenLabs Flash (about $0.04 per 1K characters) |
| Voice cloning | not available yet | ElevenLabs instant voice cloning |
| Time stretching | Rubber Band (external process), ffmpeg `atempo` | none |

**Profiles** (`--profile`, or `SCENSHOP_PROFILE`):

- `hybrid` (default): local first where the machine can run it well, cloud where it is clearly the
  better trade, for example Groq speech recognition on a machine with no GPU.
- `local`: nothing leaves the machine.
- `cloud`: cloud first, local as a fallback.

Adult-rated jobs only use providers cleared for explicit content, which by default are the local ones.

## Configuration

Settings come from, in order: command-line flags, `SCENSHOP_*` environment variables, a `.env` file,
and the user config file (`config.toml` in your platform config directory, or the path in
`SCENSHOP_CONFIG_FILE`). Nested settings use `__`: `SCENSHOP_RETENTION__DAYS=30`.

| Setting (env var) | Default | Meaning |
|---|---|---|
| `SCENSHOP_PROFILE` | `hybrid` | `hybrid`, `local` or `cloud` |
| `SCENSHOP_DATA_DIR` | platform data dir | jobs, uploads, models, logs and the job database |
| `SCENSHOP_API__HOST`, `__PORT` | `127.0.0.1`, `8765` | where `serve` listens |
| `SCENSHOP_API__API_KEY` | unset | required for any non-loopback bind |
| `SCENSHOP_API__CORS_ORIGINS` | `[]` | allowed browser origins |
| `SCENSHOP_API__ALLOW_LOCAL_PATHS` | `false` | let clients register files that already exist on the server |
| `SCENSHOP_API__MAX_UPLOAD_MB` | `8192` | upload size limit |
| `SCENSHOP_JOBS__MAX_CONCURRENT_JOBS` | `1` | jobs run at the same time |
| `SCENSHOP_RETENTION__DAYS` | `7` | delete finished jobs after this many days (use a large number to keep results longer) |
| `SCENSHOP_RETENTION__DELETE_MEDIA_ON_SUCCESS` | `false` | remove the uploaded media of a succeeded job at the next retention sweep |
| `SCENSHOP_CONTENT__DEFAULT_RATING` | `general` | rating for jobs that do not say |
| `SCENSHOP_CONTENT__ADULT_ALLOWED_CLOUD_PROVIDERS` | `[]` | cloud providers you reviewed and permit for adult jobs |
| `SCENSHOP_LOGGING__LEVEL` | `INFO` | log level |
| `SCENSHOP_STT_MODEL` | by hardware | override the Whisper model |
| `SCENSHOP_OLLAMA_BASE_URL`, `SCENSHOP_OLLAMA_MODEL` | `http://localhost:11434/v1`, `qwen3:8b` | local LLM translator |
| `SCENSHOP_OPENAI_BASE_URL`, `SCENSHOP_OPENAI_MODEL` | OpenAI | any OpenAI-compatible gateway |
| `SCENSHOP_ANTHROPIC_MODEL`, `SCENSHOP_GOOGLE_MODEL` | provider default | translation model overrides |
| `SCENSHOP_MADLAD_MODEL_DIR` | unset | a CTranslate2-converted MADLAD-400 |
| `SCENSHOP_KOKORO_MODEL_DIR` | unset | use Kokoro files you already have |
| `SCENSHOP_SEPARATION_MODEL`, `SCENSHOP_DIARIZATION_MODEL` | defaults | model overrides |
| `SCENSHOP_FAKE_PROVIDERS` | `false` | deterministic test doubles, no models or keys |

**API keys** are read from the plain names (`GROQ_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`,
`OPENAI_API_KEY`, `ELEVENLABS_API_KEY`, `HF_TOKEN`, `LOGFIRE_TOKEN`) or the `SCENSHOP_`-prefixed form.
They are held as secrets, never logged, and `doctor` only says whether each is set. Copy
[`.env.example`](.env.example) to `.env` to get started; `.env` is git-ignored.

## GPU and hardware

`scenshop doctor` shows the accelerators it found: NVIDIA CUDA, Apple MPS and MLX, and which ffmpeg
hardware encoders actually work (it runs a half-second trial encode of each).

| Hardware | Speech recognition | Other stages |
|---|---|---|
| NVIDIA GPU | faster-whisper on CUDA (WhisperX too, if installed) | pyannote, BS-Roformer and (in the CUDA image) Kokoro on the GPU |
| Apple silicon | mlx-whisper | pyannote on MPS, BS-Roformer on the CPU, VideoToolbox encoders |
| CPU only | faster-whisper, or Groq when a key is set | works, but separation is slow: use `--no-separation` for a quick dub |

### CUDA Docker image

```sh
docker run --gpus all -p 8765:8765 -v scenshop-data:/data \
  -e SCENSHOP_API__API_KEY=change-me ghcr.io/sabadia/scenshop:cuda
```

Needs the NVIDIA Container Toolkit and a driver of version 580 or newer (the bundled PyTorch uses
CUDA 13). The image contains the full local stack (Whisper, Kokoro, separation, diarization). Models
download on first use into `/data`, or ahead of time with `scenshop models pull`.

## Privacy and content policy

- **No content in telemetry.** Transcript text, translations, audio and frames are never written to
  logs, spans, metrics, error messages or `report.json`. Exceptions are recorded with their type,
  error code and stage only. Telemetry carries no content rating. See
  [ADR 0005](docs/adr/0005-logging-and-privacy.md).
- **Local data.** Jobs, uploads and models live in the data directory. New folders are owner-only.
  Finished jobs are deleted after `retention.days` (default 7), and `scenshop jobs purge` removes them
  on demand. Files you registered from your own disk are never deleted.
- **Adult content is a first-class case.** Many cloud vendors restrict explicit material, so adult
  jobs are routed only to providers marked as permitted (by default local ones). A refused line is
  retried on the next permitted provider; if none accepts it, the line keeps its original audio and
  is flagged in the report. Dialogue is never silently dropped or sanitised. Outside the dubbed lines the original vocal track is kept (and ducked by 18 dB under them), so
  non-speech sounds such as laughs and breaths are preserved. See [ADR 0006](docs/adr/0006-adult-content-and-cloning-policy.md)
  and [ADR 0007](docs/adr/0007-translation-providers-and-content-policy.md).
- **Voice cloning is opt-in and guarded.** `--clone-voice --i-have-consent` (or the API equivalent) is
  required, every speaker must have agreed, it is refused for adult-rated jobs, cloned voices are
  deleted when the job ends, and `<data dir>/audit/cloning-audit.jsonl` records consent and each voice
  created and deleted (ids only). See [ADR 0009](docs/adr/0009-voice-cloning.md).
- **Security.** Uploads are size-limited and streamed to disk, paths are validated, the API refuses a
  non-loopback bind without a key, and API keys are scrubbed. See the
  [security review](docs/security-review.md).

## Observability

Set `LOGFIRE_TOKEN` and Scenshop sends one trace per job with a child span per stage, request spans
for the API, httpx spans for provider calls, metrics (stage durations, failures, jobs by outcome, cost,
real-time factor) and grouped, sanitized error issues. Without a token nothing leaves the machine; you
can also point `OTEL_EXPORTER_OTLP_ENDPOINT` at your own backend. Everything is metadata only. Setup and
the dashboards and alerts to create are in the
[observability guide](https://sabadia.github.io/scenshop/observability/).

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `tool_missing` or "ffmpeg not found" | install ffmpeg and make sure `scenshop doctor` lists it |
| `provider_unavailable` | the provider's extra or key is missing: the message names the install command or the variable |
| Hugging Face `GatedRepoError` during diarization | accept the model conditions for `pyannote/speaker-diarization-community-1` on huggingface.co with the account that owns `HF_TOKEN` |
| `cloning_not_allowed` | the job is adult-rated, consent was not given, or your ElevenLabs plan does not include instant voice cloning |
| `content_refused` | every permitted provider refused a line: use a local translator (`ollama`, `madlad400`) or allow a reviewed cloud provider for adult jobs |
| Dub takes minutes on a laptop | separation is slow on CPU: `--no-separation`, or use the CUDA image or Apple silicon |
| Kokoro runs on the CPU in the CUDA image | use image `1.0.1` or newer; earlier images shipped a CPU-only ONNX Runtime |
| `413` on upload | raise `SCENSHOP_API__MAX_UPLOAD_MB` |
| The server will not start on `0.0.0.0` | set `SCENSHOP_API__API_KEY`; non-loopback binds require one |
| A job says `interrupted` | the server restarted mid-job: `scenshop jobs resume <id>` |
| Need to report a bug | `scenshop doctor --bundle diag.zip` (system report, redacted settings and logs; no media) and attach it |

## Project layout

```text
src/scenshop/
  domain/        pure models, events, errors, provider registry (no I/O)
  ports/         interfaces the engine depends on
  engine/        pipeline, stages, segmentation, fitting, subtitles, checkpoints
  services/      job manager, worker, stores: the application layer both front ends use
  adapters/      vendor code: ffmpeg, STT, TTS, translation, separation, diarization
  hardware/      probing and provider selection
  observability/ logging and tracing
  interfaces/    cli/ (Typer) and api/ (FastAPI)
```

The layers only depend inward (`domain ← ports ← engine ← services ← interfaces`; adapters depend on
domain and ports), enforced in CI by `import-linter`. Why it is built this way is in the
[decision records](docs/adr/README.md).

## Development

```sh
uv sync --all-groups
make setup          # git hooks
make check          # lint, types, architecture, tests
make test-int       # integration tests with real ffmpeg
make openapi        # regenerate openapi.json (CI fails on drift)
make dart-client    # prove a Dart client can be generated and compiles
uv run --group docs properdocs serve -f mkdocs.yml     # documentation site
```

Tests use fake providers; real models run only in the nightly workflow. Fixtures are synthetic: never
commit real or explicit media. See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow (issue, branch,
Conventional Commit, [intentline](https://pypi.org/project/intentline/) record, pull request).

## Stability and releases

From 1.0 the CLI, the REST API and the job events follow the
[API stability policy](docs/stability.md): additive changes in minor releases, breaking changes only in
major ones, with deprecation first. Releases are cut by release-please from Conventional Commits and
publish to PyPI (Trusted Publishing), GitHub Releases (wheel, sdist, bundles, checksums, `openapi.json`),
and GHCR (signed, attested CPU and CUDA images). The [changelog](CHANGELOG.md) lists every change.

## Documentation

The full documentation, including guides, references, operations and decision records, is at
**<https://sabadia.github.io/scenshop/>** and lives in [`docs/`](docs/).

## Acceptable use

Scenshop is a general-purpose media tool and you are responsible for the content you process. Use it
only with media you have the right to process and only with **lawful content involving consenting
adults**. Do not use it with material depicting minors or non-consensual acts. Voice cloning requires
the explicit consent of the voice owner and is disabled for adult-rated jobs. Report security problems
privately as described in [SECURITY.md](SECURITY.md).

## License

Apache-2.0. See [LICENSE.txt](LICENSE.txt). Model weights keep their own licences; the defaults are
chosen to be commercially usable ([ADR 0002](docs/adr/0002-model-licensing-policy.md)).
