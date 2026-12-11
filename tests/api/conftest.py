"""API fixtures: the real app, real spawned workers, fake providers."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from scenshop.adapters.fakes.wav import write_silence
from scenshop.config.settings import Settings
from scenshop.interfaces.api.app import create_app

KEY = "test-key-123"


@pytest.fixture(autouse=True)
def fake_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_PROVIDERS", "true")  # inherited by spawned workers


@pytest.fixture
def make_client(settings: Settings) -> Iterator[Callable[..., TestClient]]:
    opened: list[TestClient] = []

    def factory(**api: Any) -> TestClient:
        cfg = settings.model_copy(update={"fake_providers": True})
        cfg.api = cfg.api.model_copy(update=api)
        client = TestClient(create_app(cfg), headers={"X-API-Key": KEY} if cfg.api.api_key else {})
        client.__enter__()
        opened.append(client)
        return client

    yield factory
    for client in opened:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


@pytest.fixture
def secured(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client(api_key=SecretStr(KEY))


def app_of(client: TestClient) -> FastAPI:
    assert isinstance(client.app, FastAPI)
    return client.app


def wav_bytes(tmp_path: Path, seconds: float = 10.0) -> bytes:
    return write_silence(tmp_path / "gen.wav", seconds).read_bytes()


def upload(
    client: TestClient, tmp_path: Path, name: str = "clip.wav", seconds: float = 10.0
) -> str:
    response = client.post(
        "/v1/media", files={"file": (name, wav_bytes(tmp_path, seconds), "audio/wav")}
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])
