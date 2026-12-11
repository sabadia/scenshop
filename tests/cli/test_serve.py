"""``scenshop serve`` wiring (uvicorn itself is stubbed)."""

from typing import Any

import pytest
from typer.testing import CliRunner

from scenshop.interfaces.cli.app import app


def test_serve_passes_overrides_to_uvicorn(monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    seen: dict[str, Any] = {}
    monkeypatch.setattr(uvicorn, "run", lambda application, **kw: seen.update(kw, app=application))
    result = CliRunner().invoke(app, ["serve", "--port", "9100", "--api-key", "k"])
    assert result.exit_code == 0, result.output
    assert (seen["host"], seen["port"]) == ("127.0.0.1", 9100)
    assert seen["access_log"] is False


def test_serve_refuses_open_non_loopback_bind(monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda *_a, **_k: pytest.fail("must not start"))
    result = CliRunner().invoke(app, ["serve", "--host", "0.0.0.0"])
    assert result.exit_code == 2
    assert "refusing to bind" in result.output
