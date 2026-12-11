# 0002 — Commercially usable defaults only

**Status:** Accepted (2026-12-11)

## Context
The project is Apache-2.0 and may be used commercially. Many strong open speech models have non-commercial weights.

## Decision
Default providers must have weights/terms that allow commercial use. Excluded from defaults: F5-TTS (CC-BY-NC), XTTS-v2 (Coqui license), Fish/OpenAudio (non-commercial), IndexTTS2 (custom license), NLLB-200 (CC-BY-NC), Edge-TTS (unofficial service). Rubber Band is GPL, so it is only run as an external process, never linked. pyannote community-1 requires accepting gated terms with a Hugging Face token; this is documented and optional. Non-default adapters for restricted models may exist only if they are opt-in, clearly labelled, and not installed by any extra.

## Consequences
- Defaults: faster-whisper/WhisperX/mlx-whisper, Kokoro, Chatterbox Multilingual, MADLAD-400, audio-separator, pyannote community-1.
- Each adapter declares its license in metadata; `scenshop doctor` prints it.
