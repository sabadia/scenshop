import json
import logging
from collections.abc import Iterator

import pytest

from scenshop.config.settings import Settings
from scenshop.observability import logging as obs
from scenshop.observability.safe import fingerprint


@pytest.fixture(autouse=True)
def _reset_logging() -> Iterator[None]:
    yield
    obs.reset()


def _read_log(settings: Settings, interface: str = "worker") -> list[dict[str, object]]:
    for handler in logging.getLogger().handlers:
        handler.flush()
    path = settings.logs_dir / f"scenshop-{interface}.log"
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_json_file_log_has_metadata_and_extras(settings: Settings) -> None:
    obs.setup("worker", settings, console=False)
    logging.getLogger("scenshop.test").info("stage done", extra={"job_id": "j1", "stage": "mux"})
    rows = _read_log(settings)
    row = next(r for r in rows if r["message"] == "stage done")
    assert row["level"] == "INFO"
    assert row["job_id"] == "j1"
    assert row["stage"] == "mux"
    assert row["logger"] == "scenshop.test"


def test_setup_is_idempotent(settings: Settings) -> None:
    obs.setup("worker", settings, console=False)
    n = len(logging.getLogger().handlers)
    obs.setup("worker", settings, console=False)
    assert len(logging.getLogger().handlers) == n


def test_reset_removes_handlers(settings: Settings) -> None:
    before = len(logging.getLogger().handlers)
    obs.setup("worker", settings, console=False)
    assert len(logging.getLogger().handlers) > before
    obs.reset()
    assert len(logging.getLogger().handlers) == before


def test_cli_console_is_quiet_by_default(settings: Settings) -> None:
    obs.setup("cli", settings, console=True)
    console_handlers = [
        h for h in logging.getLogger().handlers if type(h).__name__ == "RichHandler"
    ]
    assert console_handlers
    assert console_handlers[0].level == logging.WARNING


def test_fingerprint_hides_content() -> None:
    fp = fingerprint("a very private line of dialogue")
    assert "private" not in fp
    assert "len=31" in fp
    assert fingerprint("x") == fingerprint("x")
    assert fingerprint("x") != fingerprint("y")


def test_trace_context_is_a_carrier(settings: Settings) -> None:
    obs.setup("worker", settings, console=False)
    assert isinstance(obs.trace_context(), dict)
