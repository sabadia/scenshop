"""Body size limits are enforced before the body is stored."""

from collections.abc import Callable, Iterator
from pathlib import Path

from fastapi.testclient import TestClient

from tests.api.conftest import app_of

MIB = 1024 * 1024


def chunks(total: int, size: int = MIB) -> Iterator[bytes]:
    sent = 0
    while sent < total:
        yield b"\0" * min(size, total - sent)
        sent += size


def test_an_oversized_declared_upload_is_refused_without_being_stored(
    make_client: Callable[..., TestClient],
) -> None:
    client = make_client(max_upload_mb=1)
    response = client.post(
        "/v1/media",
        content=b"\0" * (5 * MIB),
        headers={"content-type": "multipart/form-data; boundary=x"},
    )
    assert response.status_code == 413
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "upload_too_large"
    assert list(app_of(client).state.media_registry.root.iterdir()) == []


def test_a_chunked_upload_without_content_length_is_cut_off(
    make_client: Callable[..., TestClient],
) -> None:
    client = make_client(max_upload_mb=1)
    response = client.post(
        "/v1/media",
        content=chunks(6 * MIB),  # a generator: sent chunked, no Content-Length
        headers={"content-type": "multipart/form-data; boundary=x"},
    )
    assert response.status_code == 413
    assert list(app_of(client).state.media_registry.root.iterdir()) == []


def test_json_bodies_have_a_small_fixed_limit(client: TestClient) -> None:
    huge = client.post(
        "/v1/jobs",
        content=b"[" + b"0," * (9 * MIB) + b"0]",  # 18 MiB of JSON
        headers={"content-type": "application/json"},
    )
    assert huge.status_code == 413
    chunked = client.post(
        "/v1/jobs", content=chunks(20 * MIB), headers={"content-type": "application/json"}
    )
    assert chunked.status_code == 413


def test_normal_requests_are_unaffected(client: TestClient, tmp_path: Path) -> None:
    assert client.get("/v1/health").status_code == 200
    small = client.post("/v1/media", files={"file": ("a.wav", b"\x01" * 1000, "audio/wav")})
    assert small.status_code == 201
    assert client.post("/v1/jobs", json={"media_id": "nope"}).status_code in {404, 422}
