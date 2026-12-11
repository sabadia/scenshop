# ADR 0009: Voice cloning

Status: Accepted (M8)

## Context
Stock voices are the default. Some users want each speaker to keep their own voice. Cloning
creates a likeness of a real person, so it needs consent, it must never apply to adult-rated
material (ADR 0006), and it must leave no voice behind on a third-party account.

## Decision
- **Opt-in and consented.** `--clone-voice --i-have-consent` (API: `clone_voice` and
  `consent_acknowledged`). Missing consent or an adult rating is refused at the request model, the
  CLI, the API (422) and again in the engine just before any provider call.
- **Reference clips** are cut from the separated vocals stem: 6-15 s of one speaker alone (3 s is
  the flagged fallback), not overlapped by anyone else, not near-silent and not clipped. Speakers
  without a usable clip keep their stock voice. Without a separated stem the clip may contain
  music, which `report.json` records.
- **Provider: ElevenLabs instant voice cloning** (`POST /v1/voices/add`, `DELETE /v1/voices/{id}`).
  A voice that needs verification is deleted and refused. Voices are created per job with an
  opaque random name and **always deleted when the job ends**, including after failure or
  cancellation. A job restarted from a checkpoint clones again, because the old voices are gone.
- **Audit log** (`<data dir>/audit/cloning-audit.jsonl`, append-only, owner-only): consent recorded,
  voice created, voice deleted or delete failed, each with the job id, provider and opaque voice id.
  It never holds audio, text, file names or speaker names. A failed delete keeps the id so the
  operator can remove the voice by hand.
- **Not shipped: local Chatterbox.** `chatterbox-tts` pins torch and torchaudio 2.6, which cannot be
  resolved together with the pyannote extra (torchaudio >= 2.8) in one lock. The catalog entry stays
  so a future adapter can be added once that conflict is gone; selection already skips it when its
  module is not installed.

## Consequences
- Cloning is cloud-only for now, so cloned jobs are not private and are never adult.
- If the process is killed hard (not a normal cancel), the delete cannot run. The audit log shows
  the created voice id without a matching `voice_deleted`.
- Quality on real recordings is not yet measured: no ElevenLabs key was available during development.
