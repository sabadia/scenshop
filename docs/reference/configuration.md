# Configuration

## Where settings come from

From highest to lowest priority:

1. **Command-line flags and API request fields** (for the things a job can set).
2. **Environment variables** with the prefix `SCENSHOP_`. Nested settings use a double underscore:
   `SCENSHOP_API__PORT=9000`, `SCENSHOP_RETENTION__DAYS=30`.
3. A **`.env` file** in the directory you run from.
4. The **user config file**, `config.toml` in your platform's config directory (for example
   `~/.config/scenshop/config.toml` on Linux), or the file named by `SCENSHOP_CONFIG_FILE`.
5. The defaults below.

Unknown settings are ignored. A `config.toml` mirrors the structure:

```toml
profile = "local"
stt_model = "large-v3-turbo"

[api]
port = 9000
cors_origins = ["https://app.example.com"]

[retention]
days = 30

[content]
adult_allowed_cloud_providers = []
```

`scenshop doctor` shows the data directory and which keys are set, and the API's `GET /v1/system`
returns the same, so you can confirm what a process actually picked up.

## General

| Setting | Env var | Default | Meaning |
|---|---|---|---|
| `profile` | `SCENSHOP_PROFILE` | `hybrid` | `hybrid`, `local` or `cloud`; see [Providers](../concepts/providers.md) |
| `data_dir` | `SCENSHOP_DATA_DIR` | platform data directory | root for jobs, uploads, models, logs and the job database |
| `environment` | `SCENSHOP_ENVIRONMENT` | `local` | label sent with telemetry (`production`, `staging`, ...) |
| `fake_providers` | `SCENSHOP_FAKE_PROVIDERS` | `false` | deterministic test doubles instead of real providers: no models or keys needed |
| `stt_model` | `SCENSHOP_STT_MODEL` | by hardware | Whisper model name to use instead of the automatic choice |

## Providers per stage

Force a provider for a stage for every job (a per-job flag or request field wins over these):

| Setting | Env var | Values |
|---|---|---|
| `providers.stt` | `SCENSHOP_PROVIDERS__STT` | `whisperx`, `mlx-whisper`, `faster-whisper`, `groq-whisper` |
| `providers.diarization` | `SCENSHOP_PROVIDERS__DIARIZATION` | `pyannote`, or `none` to skip |
| `providers.separation` | `SCENSHOP_PROVIDERS__SEPARATION` | `audio-separator`, or `none` to skip |
| `providers.translation` | `SCENSHOP_PROVIDERS__TRANSLATION` | `anthropic-haiku`, `gemini-flash`, `openai-mini`, `ollama`, `madlad400` |
| `providers.tts` | `SCENSHOP_PROVIDERS__TTS` | `kokoro`, `elevenlabs-tts` |

## Provider details

| Setting | Env var | Default | Meaning |
|---|---|---|---|
| `ollama_base_url` | `SCENSHOP_OLLAMA_BASE_URL` | `http://localhost:11434/v1` | where Ollama answers |
| `ollama_model` | `SCENSHOP_OLLAMA_MODEL` | `qwen3:8b` | model used for local translation |
| `anthropic_model` | `SCENSHOP_ANTHROPIC_MODEL` | provider default | translation model override |
| `google_model` | `SCENSHOP_GOOGLE_MODEL` | provider default | translation model override |
| `openai_model` | `SCENSHOP_OPENAI_MODEL` | provider default | model name sent to the OpenAI-compatible endpoint |
| `openai_base_url` | `SCENSHOP_OPENAI_BASE_URL` | `https://api.openai.com/v1` | any OpenAI-compatible gateway, for example Groq (`https://api.groq.com/openai/v1`) |
| `madlad_model_dir` | `SCENSHOP_MADLAD_MODEL_DIR` | unset | a CTranslate2-converted MADLAD-400 directory |
| `madlad_model` | `SCENSHOP_MADLAD_MODEL` | unset | or a Hugging Face repo id holding one |
| `kokoro_model_dir` | `SCENSHOP_KOKORO_MODEL_DIR` | `<data dir>/models/kokoro` | directory with `kokoro-v1.0.onnx` and `voices-v1.0.bin`; files you supply are never deleted |
| `separation_model` | `SCENSHOP_SEPARATION_MODEL` | BS-Roformer | model file name for audio-separator |
| `diarization_model` | `SCENSHOP_DIARIZATION_MODEL` | pyannote community-1 | Hugging Face pipeline id |

## API keys

Read from the plain variable or the `SCENSHOP_`-prefixed one (the prefixed one wins). They are secrets:
never logged, never returned by the API, and `doctor` only says whether they are set.

| Key | Plain variable | Used by |
|---|---|---|
| Groq | `GROQ_API_KEY` | `groq-whisper` |
| Anthropic | `ANTHROPIC_API_KEY` | `anthropic-haiku` |
| Google | `GOOGLE_API_KEY` | `gemini-flash` |
| OpenAI (or compatible gateway) | `OPENAI_API_KEY` | `openai-mini` |
| ElevenLabs | `ELEVENLABS_API_KEY` | `elevenlabs-tts`, cloning |
| Hugging Face | `HF_TOKEN` | `pyannote` (gated weights) |
| Logfire | `LOGFIRE_TOKEN` | telemetry export |

## REST API (`api.*`)

| Setting | Env var | Default | Meaning |
|---|---|---|---|
| `api.host` | `SCENSHOP_API__HOST` | `127.0.0.1` | interface to bind; anything but loopback requires a key |
| `api.port` | `SCENSHOP_API__PORT` | `8765` | port |
| `api.api_key` | `SCENSHOP_API__API_KEY` | unset | the `X-API-Key` clients must send. Prefer the variable over `--api-key`: flags show up in `ps` |
| `api.cors_origins` | `SCENSHOP_API__CORS_ORIGINS` | `[]` | allowed browser origins, as a JSON list in the environment |
| `api.allow_local_paths` | `SCENSHOP_API__ALLOW_LOCAL_PATHS` | `false` | allow `media:register` to reference files on the server |
| `api.local_path_roots` | `SCENSHOP_API__LOCAL_PATH_ROOTS` | `[]` | when set, registered files must live under one of these folders |
| `api.max_upload_mb` | `SCENSHOP_API__MAX_UPLOAD_MB` | `8192` | largest accepted upload, checked before the file is stored |

## Jobs and retention

| Setting | Env var | Default | Meaning |
|---|---|---|---|
| `jobs.max_concurrent_jobs` | `SCENSHOP_JOBS__MAX_CONCURRENT_JOBS` | `1` | jobs running at once; each runs in its own process, so raise it only if the machine has the memory (and GPU memory) for it |
| `retention.days` | `SCENSHOP_RETENTION__DAYS` | `7` | delete finished jobs and unused uploads after this many days (the default is applied when unset; use a large number to keep results longer) |
| `retention.delete_media_on_success` | `SCENSHOP_RETENTION__DELETE_MEDIA_ON_SUCCESS` | `false` | delete the uploaded file of a succeeded job at the next retention sweep (hourly when serving, or at the next `scenshop dub`) |

## Content policy

| Setting | Env var | Default | Meaning |
|---|---|---|---|
| `content.default_rating` | `SCENSHOP_CONTENT__DEFAULT_RATING` | `general` | rating for jobs that do not say (`general` or `adult`) |
| `content.adult_allowed_cloud_providers` | `SCENSHOP_CONTENT__ADULT_ALLOWED_CLOUD_PROVIDERS` | `[]` | cloud providers you reviewed and permit for adult jobs, as a JSON list |

## Logging and telemetry

| Setting | Env var | Default | Meaning |
|---|---|---|---|
| `logging.level` | `SCENSHOP_LOGGING__LEVEL` | `INFO` | log level; the CLI flags `-v` and `-vv` raise it |
| `logging.json_file` | `SCENSHOP_LOGGING__JSON_FILE` | `true` | write a rotating JSON log to `<data dir>/logs/scenshop-<api|cli|worker>.log` |
| `logging.file_max_mb` | `SCENSHOP_LOGGING__FILE_MAX_MB` | `5` | size at which a log file rotates |
| `logging.file_backups` | `SCENSHOP_LOGGING__FILE_BACKUPS` | `5` | rotated files kept |
| `logging.logfire_enabled` | `SCENSHOP_LOGGING__LOGFIRE_ENABLED` | `true` | send telemetry when a token is present |

Standard OpenTelemetry variables (`OTEL_EXPORTER_OTLP_ENDPOINT` and friends) also work, so you can send
telemetry to your own collector. See [Observability](../observability.md).

## Examples

Fully local, nothing leaves the machine, keep results for 30 days:

```sh
export SCENSHOP_PROFILE=local SCENSHOP_RETENTION__DAYS=30
```

Groq for recognition and translation through its OpenAI-compatible endpoint, a local voice:

```sh
export GROQ_API_KEY=...
export OPENAI_API_KEY="$GROQ_API_KEY"
export SCENSHOP_OPENAI_BASE_URL=https://api.groq.com/openai/v1
export SCENSHOP_OPENAI_MODEL=openai/gpt-oss-120b
scenshop dub talk.mp4 --subs --to es --stt groq-whisper --translator openai-mini
```

A server for an app on another host:

```sh
export SCENSHOP_API__API_KEY="$(openssl rand -hex 32)"
export SCENSHOP_API__CORS_ORIGINS='["https://app.example.com"]'
scenshop serve --host 0.0.0.0
```
