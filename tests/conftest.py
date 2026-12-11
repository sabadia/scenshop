"""Shared fixtures. Every test gets an isolated environment: no real keys, config or data dir."""

import os
from pathlib import Path

import pytest

from scenshop.config.settings import Settings

# Engine tests run spans without configuring Logfire; that is fine, so do not warn about it.
os.environ.setdefault("LOGFIRE_IGNORE_NO_CONFIG", "1")

_ENV_KEYS = [
    "GROQ_API_KEY",
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
    "OPENAI_API_KEY",
    "ELEVENLABS_API_KEY",
    "HF_TOKEN",
    "LOGFIRE_TOKEN",
]


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in _ENV_KEYS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SCENSHOP_CONFIG_FILE", str(tmp_path / "no-such-config.toml"))
    monkeypatch.setenv("SCENSHOP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SCENSHOP_LOGGING__LOGFIRE_ENABLED", "false")
    monkeypatch.chdir(tmp_path)  # so a stray .env in the repo is never read


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data")
