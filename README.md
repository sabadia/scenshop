# Scenshop

AI video and audio **dubbing engine**. Point it at a video or audio file and it
detects the spoken language, then produces a **dubbed audio track** and/or
**translated subtitles** in the language you choose, preserving the original
background audio.

One core engine, two thin interfaces:

- `scenshop` — a Typer + Rich command line
- `scenshop serve` — a FastAPI REST API with Server-Sent Events progress,
  OpenAPI 3.1 schema and job cancellation (built for a future Flutter client)

> **Status:** pre-alpha, under active development. See the
> [roadmap](https://github.com/sabadia/scenshop/milestones) and `docs/adr/`.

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
