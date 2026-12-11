# 0007 — Translation providers and vendor content policy

**Status:** Accepted (2026-12-11)

## Context
Translation is the only stage where the dialogue itself is shown to a language model. Cloud LLM
vendors restrict or filter sexually explicit content and may refuse, soften or moralise (see
ADR 0006), and they receive the text. Pydantic AI covers Claude and Gemini; OpenAI-style APIs and
Ollama share one wire format.

## Decision
- **Backends.** Claude Haiku and Gemini Flash-Lite run through Pydantic AI (structured output,
  validated retries). OpenAI and Ollama use a small httpx client against the OpenAI-compatible
  `/chat/completions` API with JSON mode, so any compatible gateway works
  (`SCENSHOP_OPENAI_BASE_URL`) and the base install avoids the `openai` SDK (its 3.x line also
  conflicts with the `openai<3` constraint some developer machines carry).
- **Content classification (`allows_explicit_content`).**
  - Local: `ollama` and `madlad400` are permitted: nothing leaves the machine and a local model
    can be chosen for low refusal rates.
  - Cloud: `anthropic-haiku`, `gemini-flash`, `openai-mini` are **not permitted**. We have not
    reviewed each vendor's current usage policy and data-retention terms, and policies change.
    An operator who has done that review opts a provider in with
    `content.adult_allowed_cloud_providers`; the project does not make that call for them.
  - `openai-mini` pointed at a third-party gateway inherits the gateway's and the upstream
    vendor's policies; the operator owns that decision.
- **Refusals.** A translator reports a refusal per unit (structured flag, content-filter stop,
  HTTP 400, or an assistant-style refusal in the text). Only those units move to the next
  provider. Nothing is dropped or reworded; units nobody translates keep their original wording
  and original audio and are counted in `report.json`.
- **Unlabelled jobs.** If a cloud provider refuses on a job not rated adult, the remaining units
  are restricted to explicit-capable providers (the job is promoted to adult routing) and
  `report.json` records `promoted_to_adult_routing`.
- **MADLAD-400** is the refusal-free fallback but only does plain translation (no length budget,
  glossary or shortening). Weights are supplied by the operator from a conversion of the official
  `google/madlad400-3b-mt`; no unvetted third-party weights are fetched.
- **Privacy.** Prompts contain dialogue; logs, spans, usage records and error messages never do.
  Pydantic AI instrumentation is enabled with `include_content=False`.
- **Cost.** Each provider call records tokens and an estimated USD cost (offline price data);
  `--max-cost` stops the job between batches (it can overshoot by one batch).

## Consequences
- Adult jobs use local models by default, with quality below the best cloud models.
- Adding a cloud provider means adding an entry here with its review status before it can be
  marked as permitted.
- Vendor policy details are deliberately not asserted in this repository; re-review before opt-in.
