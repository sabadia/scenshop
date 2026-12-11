"""Process-wide logging and tracing setup (ADR 0005).

Call :func:`setup` once per process (CLI, API server, each worker subprocess).
Only metadata may be logged: ids, stages, providers, durations, counts, costs.
Never log transcript or translation text, audio, or frames; use
:func:`scenshop.observability.safe.fingerprint` when a text reference is needed.
"""

import contextlib
import json
import logging
import sys
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from typing import Any, Literal

import logfire
from rich.console import Console
from rich.logging import RichHandler

from scenshop import __version__
from scenshop.config.settings import Settings

Interface = Literal["cli", "api", "worker"]

# Extra scrubbing on top of Logfire's defaults: credentials that appear inside strings.
SCRUB_PATTERNS = [
    r"sk-[A-Za-z0-9_\-]{16,}",
    r"gsk_[A-Za-z0-9]{16,}",
    r"hf_[A-Za-z0-9]{16,}",
    r"Bearer\s+\S+",
    r"x-api-key",
    r"segment_text",
    r"translated_text",
    r"source_text",
    r"transcript_text",
]

_STANDARD_ATTRS = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
    "message",
    "asctime",
    "taskName",
}
_state: dict[str, Any] = {}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        payload.update(
            {
                key: value
                for key, value in record.__dict__.items()
                if key not in _STANDARD_ATTRS and not key.startswith("_")
            }
        )
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


class _NoExceptionDetails(logging.Filter):
    """Keep tracebacks out of Logfire: log-record exceptions carry their message and causes.

    Provider and validation errors can embed dialogue. The local JSON log keeps the full
    traceback; Logfire gets the exception type and, via spans, a sanitized stack (see tracing.py).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info:
            exc_type = record.exc_info[0]
            record.msg = f"{record.getMessage()} [{exc_type.__name__ if exc_type else 'error'}]"
            record.args = None
            record.exc_info = None
            record.exc_text = None
        return True


def _level(name: str) -> int:
    return logging.getLevelNamesMapping().get(name.upper(), logging.INFO)


def setup(
    interface: Interface,
    settings: Settings,
    *,
    verbosity: int = 0,
    console: bool = True,
) -> None:
    """Configure logging, file logs and Logfire for this process. Idempotent."""
    key = (interface, settings.data_dir, verbosity, console)
    if _state.get("key") == key:
        return
    reset()

    level = max(logging.DEBUG, _level(settings.logging.level) - 10 * verbosity)
    root = logging.getLogger()
    root.setLevel(level)
    handlers: list[logging.Handler] = []

    if console:
        if interface == "cli":
            # keep the console quiet so it does not fight Rich progress bars
            console_level = logging.WARNING if verbosity == 0 else level
            h: logging.Handler = RichHandler(
                console=Console(stderr=True),
                show_path=False,
                markup=False,
                rich_tracebacks=False,
            )
            h.setLevel(console_level)
        else:
            h = logging.StreamHandler(sys.stderr)
            h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        handlers.append(h)

    if settings.logging.json_file:
        settings.logs_dir.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(
            settings.logs_dir / f"scenshop-{interface}.log",
            maxBytes=settings.logging.file_max_mb * 1024 * 1024,
            backupCount=settings.logging.file_backups,
            encoding="utf-8",
        )
        fh.setFormatter(JsonFormatter())
        handlers.append(fh)

    token = settings.secret("logfire_token")
    logfire.configure(
        send_to_logfire="if-token-present" if settings.logging.logfire_enabled else False,
        token=token,
        service_name=f"scenshop-{interface}",
        service_version=__version__,
        environment=settings.environment,
        console=False,
        distributed_tracing=interface == "worker",
        inspect_arguments=False,
        scrubbing=logfire.ScrubbingOptions(extra_patterns=SCRUB_PATTERNS),
    )
    remote = logfire.LogfireLoggingHandler(console_log=False)
    remote.addFilter(_NoExceptionDetails())
    handlers.append(remote)
    # LLM calls are traced for timing and token counts only: prompts and replies are the dialogue
    # (possibly adult content) and must never leave the machine (ADR 0005/0006).
    with contextlib.suppress(Exception):
        logfire.instrument_pydantic_ai(include_content=False, include_binary_content=False)
    if settings.logging.logfire_enabled:
        _instrument_clients(interface)

    for handler in handlers:
        root.addHandler(handler)
    _state.update(key=key, handlers=handlers)


def _instrument_clients(interface: Interface) -> None:
    """Outgoing HTTP calls as spans (URL, status, timing; never bodies or headers)."""
    with contextlib.suppress(Exception):
        logfire.instrument_httpx(capture_headers=False)
        # the spans replace httpx's own "HTTP Request: ..." log lines
        logging.getLogger("httpx").setLevel(logging.WARNING)
    if interface == "api":  # one long-lived process: CPU, memory and thread metrics are useful
        with contextlib.suppress(Exception):
            logfire.instrument_system_metrics()


def _safe_request_attributes(_request: Any, attributes: dict[str, Any]) -> dict[str, Any]:
    """Request spans keep which fields failed validation and why, never the values sent."""
    errors = attributes.get("errors") or []
    if not errors:
        return {}
    return {
        "errors": [
            {"loc": list(map(str, e.get("loc", ()))), "type": str(e.get("type", ""))}
            for e in errors
            if isinstance(e, dict)
        ]
    }


def instrument_fastapi(app: Any, settings: Settings) -> None:
    """Request spans for the API: route, status and timing, no headers, bodies or arguments."""
    if not settings.logging.logfire_enabled:
        return
    with contextlib.suppress(Exception):
        logfire.instrument_fastapi(
            app,
            capture_headers=False,
            record_send_receive=False,
            request_attributes_mapper=_safe_request_attributes,
            excluded_urls=r".*/events$",  # long-lived SSE streams would be one endless span
        )


def reset() -> None:
    """Remove handlers installed by :func:`setup` (used by tests and re-configuration)."""
    root = logging.getLogger()
    for handler in _state.get("handlers", []):
        root.removeHandler(handler)
        handler.close()
    _state.clear()


def trace_context() -> dict[str, str]:
    """Carrier to hand to a worker subprocess so its spans join the parent trace."""
    return dict(logfire.get_context())


def attach_trace(carrier: dict[str, str]) -> AbstractContextManager[None]:
    """Join the trace of the process that spawned this worker (no-op for an empty carrier)."""
    if not carrier:
        return nullcontext()
    return logfire.attach_context(carrier)
