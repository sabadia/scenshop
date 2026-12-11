# Observability with Logfire

Scenshop reports to [Pydantic Logfire](https://logfire.pydantic.dev) when `LOGFIRE_TOKEN` is set,
and stays fully local when it is not. Everything below fits the free tier.

```sh
export LOGFIRE_TOKEN=...        # a write token for your project (US or EU, taken from the prefix)
scenshop dub talk.mp4 --subs --to es
```

## What is recorded

| Signal | Where | Contents |
|---|---|---|
| Trace per job | `job {job_id}` span with one `stage {stage}` child per pipeline stage | job id, stage name and index, output kinds, target language, duration |
| Exceptions | on the failing stage and job spans, so Logfire can group them into issues | exception type, error code, stage and the stack frames |
| Provider calls | HTTP client spans | method, host, path, status, timing |
| API requests | FastAPI spans (the `serve` command) | route, status, timing, and for invalid input only *which field* failed and why |
| LLM calls | Pydantic AI spans | model, token counts and timing |
| Metrics | stage duration, stage failures, jobs finished by outcome, job duration, job cost, real-time factor, process CPU and memory (API) | numbers only |
| Logs | standard logging | messages with ids and counts |

## What is never recorded

Transcript and translation text, audio and video, frames, request bodies, headers, and API keys.
Telemetry about adult-rated jobs is identical to any other job (it carries no rating). Two
protections make this hold even when a provider echoes content back in an error:

- failures are recorded as a *sanitized* exception (type, code and stage, never the message or
  the chain of causes behind it), and
- log records sent to Logfire lose their exception text; the local JSON log keeps the full
  traceback for your own debugging.

## In Logfire

- **Live view and Explore** (SQL over `records`): for example the slowest stage today:
  `SELECT attributes->>'stage' AS stage, approx_percentile_cont(duration, 0.95) FROM records WHERE span_name = 'stage {stage}' GROUP BY 1`.
- **Issues** (error tracking): turn on in the project's Issues page to get exceptions grouped by
  type and location. This is a one-time click in the Logfire UI.
- **Dashboard** "Scenshop overview": jobs by outcome, stage latency and failures, errors by cause,
  provider calls by host.
- **Alerts**: a job failed, an unexpected internal error, and a provider error rate above 50 %.
  Add a notification channel (Slack, Discord, webhook) in the Logfire settings to be told.

Set `SCENSHOP_LOGGING__LOGFIRE_ENABLED=false` to disable sending even when a token is present.
