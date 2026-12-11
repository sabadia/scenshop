# 0004 — Sync via length-budgeted translation, then time-stretch

**Status:** Accepted (2026-12-11)

## Context
No commercially usable open TTS model offers reliable target-duration control (IndexTTS2's is unreleased and its license is restricted).

## Decision
Per dub unit: (1) translate with a `max_chars` budget derived from unit duration and the target language's speaking rate; (2) synthesize and measure; (3) if the clip overflows by at most 18% apply high-quality time-stretching (ffmpeg `rubberband` filter, else `rubberband` CLI, else `atempo` up to 10%); (4) otherwise re-translate shorter (at most 2 retries), then borrow silence from the following gap; (5) pad underflow. Every unit's final drift is recorded in `report.json`.

## Consequences
- Quality depends on the translator following length budgets; evals track length compliance.
- Time-stretching is capped to keep speech natural.
