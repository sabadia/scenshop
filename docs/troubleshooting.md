# Troubleshooting

Start with `scenshop doctor`. It prints the hardware it found, which providers are usable, which keys are
set, and what a job would use for each stage. Most problems show up there. Add `--json` for a
machine-readable report and `--bundle diag.zip` for something to attach to a bug report.

Add `-v` or `-vv` *before* the command for more log detail (`scenshop -vv dub ...`); it is a global option. The full JSON logs are in `<data dir>/logs/`.

## Installation and tools

| Symptom | Cause and fix |
|---|---|
| `tool_missing`, "ffmpeg not found" | install ffmpeg (a recent version; `brew install ffmpeg`, `apt install ffmpeg`) so that `ffmpeg` and `ffprobe` are on `PATH` |
| Dub is not time-stretched cleanly, `doctor` says "atempo" | your ffmpeg has no `rubberband` filter and there is no `rubberband` program. It still works, with slightly lower stretch quality. Install `rubberband-cli` for the best result |
| `provider_unavailable: ... install scenshop[...]` | the optional extra is missing: `uv tool install "scenshop[local-stt,local-tts,separation,diarization]"` |
| `uv tool install` pulls a CPU PyTorch on a GPU machine | use the Docker CUDA image, or install into a source checkout (`uv sync --extra ...`), whose lock file selects the right PyTorch build |
| `ModuleNotFoundError` for a local provider after upgrading | reinstall with the extras again; an upgrade replaces the tool environment |

## Recognition and language

| Symptom | Cause and fix |
|---|---|
| `language_not_detected` | detection was below 0.6 confidence with `--yes`, or no speech was found. Pass `--from xx` |
| The detected language is wrong | confirm another one at the prompt, or pass `--from`. Music-heavy intros fool detection; detection uses speech-only windows but a short clip may have too little speech |
| Text appears where nobody speaks | the hallucination and VAD filters remove most of it; if some remains use a larger model (`SCENSHOP_STT_MODEL=large-v3-turbo`) |
| Recognition is slow on a laptop | the `small` model runs on CPU; use Groq (`--stt groq-whisper`, about $0.04 per audio hour) or an Apple/NVIDIA machine |

## Translation

| Symptom | Cause and fix |
|---|---|
| `content_refused` | every permitted provider refused a line. Use a local translator (`--translator ollama` or `madlad400`), or add a reviewed cloud provider to `content.adult_allowed_cloud_providers` for adult jobs, or write the line yourself in [Editing](guides/editing.md) |
| `provider_failed` with a 4xx from an OpenAI-compatible gateway | check `SCENSHOP_OPENAI_BASE_URL` and `SCENSHOP_OPENAI_MODEL`. With Groq use `openai/gpt-oss-120b`; `llama-3.3-70b-versatile` is not available there |
| Some lines stay in the original audio | the line was refused by every provider, or was too long to fit: see `refused_unit_ids` and `fit_strategies` in the [report](reference/report.md) |
| Names are translated | pin them with `--glossary "Name=Name"` |

## Dubbing

| Symptom | Cause and fix |
|---|---|
| A dub takes minutes on a laptop | separation is slow on a CPU. Use `--no-separation`, or an NVIDIA GPU or Apple silicon; see [Benchmarks](benchmarks/README.md) |
| Diarization fails with `GatedRepoError` | on huggingface.co, accept the conditions of `pyannote/speaker-diarization-community-1` with the account that owns `HF_TOKEN` (the error says "could not load the pyannote pipeline"). Or use `--no-diarization` |
| The dub has no music, only voices | the job ran with `--no-separation`, or separation was not installed (`scenshop[separation]`) |
| Voices are the same for everyone | there was a single speaker, diarization was off or unavailable, or you passed `--voice` |
| `cloning_not_allowed` | your ElevenLabs plan does not include **instant voice cloning**, or it rejected the sample. (An adult-rated job or a missing `--i-have-consent` is refused earlier as a usage error.) See [Voice cloning](guides/voice-cloning.md) |
| Kokoro does not know my language | Kokoro covers 8 languages; the job moves on to a voice provider that covers the language (ElevenLabs, with a key). With only Kokoro available, choose a supported language |
| A cloud synthesis call fails with 401/403 | the key is wrong or lacks the permission; check with `doctor`. `402` means the account is out of credit |
| The mixed audio is quiet or clipped | it is normalised to -16 LUFS with a true-peak limit; if the original is extremely loud, `loudness_input_lufs` in the report shows it |

## GPU and Docker

| Symptom | Cause and fix |
|---|---|
| `doctor` shows no CUDA | check `nvidia-smi` works on the host and that the container was started with `--gpus all` (Docker) or `--device nvidia.com/gpu=all` (Podman) |
| The CUDA image fails to start the GPU, driver errors | the bundled PyTorch needs a driver of version 580 or newer |
| Kokoro or separation runs on the CPU in the CUDA image | use image 1.0.1 or newer. Earlier images shipped the CPU-only ONNX Runtime. Verify with the command in the [Docker guide](guides/docker-gpu.md#cuda-image) |
| `no space left on device` while pulling or building | the CUDA image needs about 19 GB to pull and 50 GB to build; free space with `docker system df` then `docker image prune -a` and `docker builder prune` |
| Output files cannot be written from a CLI container | the container user is uid 10001; give it a writable output folder |
| The server does not start in a container | it refuses a non-loopback bind without a key: set `SCENSHOP_API__API_KEY` |

## API

| Symptom | Cause and fix |
|---|---|
| `401 unauthorized` | send `X-API-Key`; check there is no trailing space or newline in the key |
| `413 upload_too_large` | raise `SCENSHOP_API__MAX_UPLOAD_MB`, and any proxy limit in front (nginx `client_max_body_size`) |
| `403 forbidden` on `media:register` | `SCENSHOP_API__ALLOW_LOCAL_PATHS=true` and the file under `SCENSHOP_API__LOCAL_PATH_ROOTS` |
| `409 job_state_conflict` | the action does not fit the state, for example editing a running job; read `state` |
| The event stream stops after a while | a proxy closed an idle connection or buffers the response: disable buffering (`proxy_buffering off`) and raise the read timeout. Reconnect with `Last-Event-ID` to continue |
| A browser app gets CORS errors | add its origin to `SCENSHOP_API__CORS_ORIGINS` |
| A job disappeared | retention removed it after `retention.days` (7). Raise the setting |
| A job says `interrupted` | the server restarted while it ran. `scenshop jobs resume <id>` or `POST /v1/jobs/{id}/resume` |

## Logfire and telemetry

| Symptom | Cause and fix |
|---|---|
| Nothing appears in Logfire | `LOGFIRE_TOKEN` must be set in the process that runs the job, and `logging.logfire_enabled` must be true. Telemetry is off without a token |
| No Issues appear | turn on Error tracking for the project once in the Logfire UI |
| A trace shows `stage=-` in an error | known cosmetic limitation of the stage-level message; the job-level span has the stage |

## Still stuck

Run `scenshop doctor --bundle diag.zip`, skim the logs in it, and open an issue at
<https://github.com/sabadia/scenshop/issues> with the command you ran, the error code, and the
archive. Do not attach your media. For a security problem follow `SECURITY.md` instead of opening a
public issue.
