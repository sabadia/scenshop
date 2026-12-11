# 0005 — Logfire-based observability that never carries content

**Status:** Accepted (2026-12-11)

## Context
We want production-grade traces and logs, but inputs can be private or explicit.

## Decision
Use Logfire (`send_to_logfire="if-token-present"`) plus a stdlib logging bridge and a rotating local JSON log. Spans per job and stage carry metadata only: ids, stage, provider, model, durations, audio seconds, token counts, cost, hardware. Transcript/translation text, audio and frames are never logged or put in spans; LLM instrumentation is configured to exclude message content; scrubbing patterns cover text fields. Without a token nothing leaves the machine; `OTEL_EXPORTER_OTLP_ENDPOINT` can target a self-hosted backend.

## Consequences
- Debugging relies on ids, metrics and `report.json` rather than content.
- Bug reports use `scenshop doctor --bundle`, which contains no media or text.
