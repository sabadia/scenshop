# 0006 — Content rating, provider routing and cloning policy

**Status:** Accepted (2026-12-11)

## Context
Inputs may include lawful adult content. Many cloud LLM/TTS vendors restrict explicit content, may refuse or sanitise it, and may retain data. Whisper hallucinates text on non-speech vocalisations.

## Decision
- Every job has `content_rating: general | adult`. Adapters declare `allows_explicit_content`, set from a documented review of each vendor's usage policy (until reviewed: not permitted). Adult jobs are routed only to permitted providers, local-first.
- Translators detect refusals/safety blocks and retry on the next permitted provider; dialogue is never silently dropped or sanitised. Unresolved units keep the original audio and are listed in `report.json`.
- STT uses VAD gating and hallucination filters; the mixer keeps the original vocal stem outside dub units so non-verbal sounds survive.
- Voice cloning is opt-in (`--clone-voice --i-have-consent`) and is rejected for adult jobs.
- No content in logs; retention and purge are configurable; no thumbnails are generated.
- Acceptable use: lawful content involving consenting adults only; repository fixtures are synthetic.

## Consequences
- Some quality/cost trade-offs for adult jobs (local models).
- Provider policy reviews are tracked as ADR updates when providers are added.
