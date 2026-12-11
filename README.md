# Scenshop

AI video and audio **dubbing engine**. Point it at a video or audio file and it
detects the spoken language, then produces a **dubbed audio track** and/or
**translated subtitles** in the language you choose, preserving the original
background audio.

One core engine, two thin interfaces:

- `scenshop` — a Typer + Rich command line
- `scenshop serve` — a FastAPI REST API with Server-Sent Events progress,
  OpenAPI 3.1 schema and job cancellation (built for a future Flutter client)

> **Status:** 1.0. The CLI, the REST API and the job events follow the
> [API stability policy](docs/stability.md). See the
> [roadmap](https://github.com/sabadia/scenshop/milestones), the [decision records](docs/adr/README.md),
> and the [security review](docs/security-review.md).
> The documentation site is built from `docs/` (`uv run --group docs properdocs serve -f mkdocs.yml`).

## Highlights
- **Hybrid by design:** local models (WhisperX / mlx-whisper / faster-whisper, Kokoro, Chatterbox, pyannote, audio-separator) with optional low-cost cloud providers (Groq, ElevenLabs, Claude/Gemini for translation).
- **Hardware aware:** probes CUDA, Apple MPS/MLX/VideoToolbox, ffmpeg encoders at runtime and falls back gracefully to CPU. `scenshop doctor` shows what was found.
- **Sync that sounds natural:** length-budgeted translation, per-segment fitting with high-quality time-stretching, loudness-normalised mix.
- **Observable:** structured logs and traces with [Logfire](https://pydantic.dev/logfire) (opt-in via `LOGFIRE_TOKEN`); transcript text and media never leave the machine through telemetry.
- **Adult-content aware:** jobs carry a content rating; explicit content is routed only to permitted (by default local) providers.

## Quick start
```sh
uv sync --all-groups
uv run scenshop --version
make check
```
Requires Python 3.12+, [uv](https://docs.astral.sh/uv/) and `ffmpeg`.

## Translated subtitles
```sh
uv sync --extra local-stt            # faster-whisper (or --extra mlx on Apple Silicon)
export ANTHROPIC_API_KEY=...         # or GOOGLE_API_KEY / OPENAI_API_KEY, or run Ollama locally

scenshop inspect talk.mp4 --detect                       # language + confidence
scenshop dub talk.mp4 --subs --to en                     # confirm language, write .srt, embed a soft-sub track
scenshop dub talk.mp4 --subs --to en --yes --subs-format srt,vtt --source-subs \
    --glossary "Meister=Master" --max-cost 0.50
```
The first translator that is configured and permitted is used; lines it refuses go to the next
permitted provider, and nothing is dropped or reworded. Per-job token counts and estimated cost
are in the job's `report.json` (never any text). Useful settings (environment, prefix
`SCENSHOP_`): `STT_MODEL`, `ANTHROPIC_MODEL`, `GOOGLE_MODEL`, `OPENAI_MODEL`,
`OPENAI_BASE_URL` (any OpenAI-compatible gateway), `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, and
`MADLAD_MODEL_DIR` (see `docs/adr/0007-translation-providers-and-content-policy.md`).
Adult-rated jobs (`--adult`) only use local translators unless you opt a cloud provider in.

## Dubbed audio
```sh
uv sync --extra local-stt --extra local-tts --extra separation   # add --extra diarization for speakers
scenshop dub talk.mp4 --audio --to es --yes                      # dub track, mixed over the original background
scenshop dub talk.mp4 --audio --subs --to es --yes               # dub track plus soft subtitles
```
The dub becomes the first (default) audio track, tagged with its language; the original audio is
kept as a second track unless you pass `--replace-original`. Each line is fitted into its slot by shortening the
translation, then a gentle speed-up (at most 18%), and a clip is never allowed to run into the
next line. The mix is ducked under the new voice, normalised to -16 LUFS and re-encoded as AAC.

- **Voices:** Kokoro runs locally (en, es, fr, hi, it, ja, pt, zh). Its model files (about 350 MB)
  are downloaded once into the models directory and checked against pinned SHA-256 digests;
  set `SCENSHOP_KOKORO_MODEL_DIR` to use files you already have. ElevenLabs is used when
  `ELEVENLABS_API_KEY` is set and the job is not adult-rated.
- **Background:** `audio-separator` (BS-Roformer) splits vocals from music and effects. The
  weights download on first use; override the model with `SCENSHOP_SEPARATION_MODEL`.
- **Speed:** separation is the slow part on CPU-only machines (minutes for a short clip). Pass
  `--no-separation` to skip it (the dub is then mixed without the original music and effects), or
  `--no-diarization` to use one voice for everyone.
- **Speakers:** pyannote community-1 gives each speaker their own voice. The weights are gated:
  accept the model conditions on Hugging Face and set `HF_TOKEN`. Override with
  `SCENSHOP_DIARIZATION_MODEL`.
- **Models:** `scenshop models ls` shows what is on disk, `scenshop models pull kokoro` (or
  `faster-whisper`, `audio-separator`) downloads and verifies a provider's files ahead of time,
  and `scenshop models rm <provider>` frees the space. Files you supplied yourself (for example via
  `SCENSHOP_KOKORO_MODEL_DIR`) are never deleted.
- **Voice cloning** (optional, off by default): `scenshop dub talk.mp4 --audio --clone-voice
  --i-have-consent` gives each speaker a voice cloned from their own speech, through ElevenLabs
  (needs `ELEVENLABS_API_KEY`). Only use it when every speaker agreed. It is refused for adult-rated
  jobs, the cloned voices are deleted when the job ends, and
  `<data dir>/audit/cloning-audit.jsonl` records consent and each voice created or deleted (ids only,
  never audio or text). Speakers with too little clean solo speech keep a stock voice. See
  [ADR 0009](docs/adr/0009-voice-cloning.md).
- **Fix a line and render again:** `scenshop jobs transcript <job>` lists the translated lines,
  `scenshop jobs edit <job> 3="better wording"` changes them and `scenshop jobs rerender <job>
  [--voice V]` builds the subtitles and dub again. Recognition, separation and translation are not
  repeated, only synthesis, fitting, mixing and muxing. The same is available over the API as
  `GET/PUT /v1/jobs/{id}/transcript` and `POST /v1/jobs/{id}/rerender` (the job must be finished;
  an edited line the provider had refused becomes dubbable). A cloned-voice job clones again.
- **Retention:** finished jobs (files, transcripts and outputs) and the uploads nothing refers to are
  removed after `retention.days` (default 7; `SCENSHOP_RETENTION__DAYS`, or leave it unset to keep
  everything). The API server checks hourly and `scenshop dub` checks before it starts. Run
  `scenshop jobs purge [--older-than 7d | --all] [--dry-run] [--yes]` yourself at any time. Files
  you registered from your own disk are never deleted and the cloning audit log is kept.
- **Time stretching** uses ffmpeg's `rubberband` filter or the `rubberband` CLI when present and
  `atempo` otherwise (`scenshop doctor` shows which).

## REST API

    scenshop serve                       # http://127.0.0.1:8765, docs at /docs
    SCENSHOP_API__API_KEY=secret scenshop serve --host 0.0.0.0

The server binds to loopback by default and **refuses to listen on any other interface without an
API key** (sent as `X-API-Key`). Typical flow:

1. `POST /v1/media` (multipart upload) returns a `media_id`.
2. `POST /v1/jobs` with `{"media_id": ..., "outputs": {"subtitles": true}}` returns `202` and a job.
3. `GET /v1/jobs/{id}/events` streams progress as server-sent events; reconnect with
   `Last-Event-ID` to replay what you missed. If the language needs confirming, answer with
   `POST /v1/jobs/{id}/confirm`.
4. Download results from the `url` of each artifact (Range requests are supported).

Errors are `application/problem+json` with a stable `code`; they never echo your input back.
The contract is committed as [`openapi.json`](openapi.json), and CI proves a Dart client can be
generated from it and compiles (`make dart-client`).

### Docker

    docker build -t scenshop .
    docker run -p 8765:8765 -v scenshop-data:/data -e SCENSHOP_API__API_KEY=change-me scenshop

The image is CPU-only, runs as a non-root user and keeps jobs, uploads and downloaded models in
the `/data` volume. Set `SCENSHOP_FAKE_PROVIDERS=true` to try the API without any models or keys.

## Acceptable use
Scenshop is a general-purpose media tool. You are responsible for the content
you process. Use it only with media you have the right to process, and only
with **lawful content involving consenting adults**. Do not use it with
material depicting minors or non-consensual acts. Voice cloning (when
available) requires explicit consent of the voice owner and is disabled for
adult-rated jobs.

## Contributing
See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are tracked with
[intentline](https://pypi.org/project/intentline/) records and a GitHub Project.

## License
Apache-2.0 — see [LICENSE.txt](LICENSE.txt).
