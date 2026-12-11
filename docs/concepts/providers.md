# Providers and profiles

Every stage that needs a model has several **providers**. For each job Scenshop builds an ordered list
of candidates per stage, drops the ones that are not allowed or not available, and uses the first
that is left. `scenshop doctor` shows the outcome and the reason for every skipped provider, and
`GET /v1/system` returns the same for API clients.

## The providers

| Stage | Provider name | Runs | Needs | Notes |
|---|---|---|---|---|
| Speech to text | `whisperx` | local, CUDA or CPU | the `whisperx` package (in no extra: `uv pip install whisperx`) | WhisperX large-v3-turbo with alignment; preferred on CUDA hardware when installed |
| | `mlx-whisper` | local, Apple silicon | `mlx` | |
| | `faster-whisper` | local, CUDA or CPU | `local-stt` | the portable default |
| | `groq-whisper` | cloud | `GROQ_API_KEY` | Whisper large-v3-turbo, about $0.04 per audio hour |
| Speakers | `pyannote` | local | `diarization`, `HF_TOKEN` | community-1; the weights are gated on Hugging Face |
| Separation | `audio-separator` | local | `separation` | BS-Roformer, vocals versus music and effects |
| Translation | `anthropic-haiku` | cloud | `ANTHROPIC_API_KEY` | Claude Haiku 5.5 by default |
| | `gemini-flash` | cloud | `GOOGLE_API_KEY` | Gemini Flash-Lite |
| | `openai-mini` | cloud | `OPENAI_API_KEY` | any OpenAI-compatible gateway via `SCENSHOP_OPENAI_BASE_URL` |
| | `ollama` | local | a running Ollama | `SCENSHOP_OLLAMA_MODEL`, default `qwen3:8b` |
| | `madlad400` | local | `local-mt` and a converted model | no refusals, plain machine translation without length control |
| Text to speech | `kokoro` | local | `local-tts` | Apache-2.0, 8 languages: en, es, fr, hi, it, ja, pt, zh |
| | `elevenlabs-tts` | cloud | `ELEVENLABS_API_KEY` | Flash, about $0.04 per 1K characters; supports cloning on plans that include it |
| Time stretch | `rubberband`, `atempo` | local | `rubberband` binary or ffmpeg filter / ffmpeg | Rubber Band is GPL and is only ever run as a separate process |

**Not available yet.** The provider registry also lists ElevenLabs Scribe (speech to text), Chatterbox
Multilingual (local voices and cloning) and Google Chirp 3 HD (cloud voices), but no adapter for them is
shipped, so they cannot be selected. Chatterbox is blocked by a dependency conflict between its pinned
PyTorch and the pyannote extra ([ADR 0009](../adr/0009-voice-cloning.md)). Until it lands, **voice
cloning is cloud-only** (ElevenLabs).

Default model weights are chosen to be commercially usable ([ADR 0002](../adr/0002-model-licensing-policy.md)).
Excluded on licence grounds: F5-TTS, XTTS-v2, Fish/OpenAudio, IndexTTS2 and NLLB-200.

## Profiles

The **profile** sets the order of local and cloud candidates:

| Profile | Order | Use when |
|---|---|---|
| `hybrid` (default) | local first where the machine can run it well; cloud first for speech recognition on a machine with no accelerator | you want the best result per dollar |
| `local` | local providers only | nothing may leave the machine |
| `cloud` | cloud first, local as a fallback | you want speed and have keys |

Set it per job (`--profile`, API `profile`) or globally (`SCENSHOP_PROFILE`).

## How a provider is chosen

For each stage, in order:

1. **Preference order** from the profile and hardware: for example on NVIDIA hardware speech
   recognition tries `whisperx` then `faster-whisper`, on Apple silicon `mlx-whisper` then
   `faster-whisper`.
2. **Content rating.** For an adult-rated job a provider is only allowed if it is marked as permitting
   explicit content, or you listed it in `content.adult_allowed_cloud_providers`.
3. **Capability.** A TTS provider must support the target language, and the cloning-capable ones only
   are considered when cloning was requested.
4. **Availability.** The extra must be installed and the key must be set; the reason is shown by
   `doctor`. Ollama is not probed: if its server does not answer, that translator fails at call time and
   the next candidate is tried.
5. The **first remaining candidate** wins. Required stages with no candidate stop the job with
   `provider_unavailable` and a message that names what to install or set. Separation and diarization
   are optional: without them the dub is mixed without the original background, or uses one voice.

## Forcing a provider

```sh
scenshop dub talk.mp4 --audio --to es --stt groq-whisper --translator ollama --tts kokoro
```

In the API use `providers`: `{"stt": "groq-whisper", "translation": "ollama", "tts": "kokoro"}`. An
explicit choice is **honoured or reported, never silently swapped**: if the provider is not allowed or
not available the job fails with the reason. For the optional stages (`separation`, `diarization`) the
value `none` turns them off.

## Cost

Cloud providers have list prices in the registry, used only for **estimates**. Before a job spends
anything Scenshop computes an estimate (speech minutes, translation tokens, synthesized characters) and
shows it at confirmation. `--max-cost` (API `max_cost_usd`) aborts the job with `cost_limit_exceeded`
if the estimate is above your limit; the check runs after language detection, so a cloud detection call can already have been made. Actual usage is tracked per job and
written to the report; providers without a known price are listed as `unpriced_providers`.

Rough numbers for a 10-minute video with local speech recognition and voices: translation costs under
$0.01. Using ElevenLabs Flash adds about $0.35, and Groq speech recognition on a CPU-only machine adds
under $0.01.

## Hardware and acceleration

| Provider | CUDA | Apple (MPS/MLX) | CPU |
|---|---|---|---|
| WhisperX, faster-whisper | yes | no | yes |
| mlx-whisper | no | yes | no |
| pyannote | yes | yes (MPS) | yes, slowly |
| audio-separator | yes | runs on the CPU | yes, slowly |
| Kokoro (ONNX) | yes, in the CUDA image | no | yes |
| MADLAD-400 | yes | no | yes |

Details and the GPU image are in [Docker and GPU](../guides/docker-gpu.md).
