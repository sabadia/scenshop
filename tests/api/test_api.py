"""REST API behaviour. Jobs run in real spawned workers with deterministic fake providers."""

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.jobs import DubOptions, DubRequest
from scenshop.interfaces.api.app import create_app
from scenshop.interfaces.api.openapi import generate, render
from scenshop.interfaces.api.schemas import JobCreate, JobRequestView
from tests.api.conftest import KEY, app_of, upload

pytestmark = pytest.mark.integration
JSON_PROBLEM = "application/problem+json"


def wait_state(
    client: TestClient, job_id: str, *states: str, timeout: float = 60
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while True:
        job = client.get(f"/v1/jobs/{job_id}").json()
        if job["state"] in states:
            return job  # type: ignore[no-any-return]
        assert time.monotonic() < deadline, f"timed out in state {job['state']}"
        time.sleep(0.1)


def create_job(client: TestClient, media_id: str, **kw: Any) -> dict[str, Any]:
    body = {"media_id": media_id, "outputs": {"subtitles": True}, "auto_confirm": True, **kw}
    response = client.post("/v1/jobs", json=body)
    assert response.status_code == 202, response.text
    assert response.headers["location"] == f"/v1/jobs/{response.json()['id']}"
    return response.json()  # type: ignore[no-any-return]


def parse_sse(text: str) -> list[dict[str, str]]:
    events = []
    for block in text.strip().split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.splitlines():
            key, _, value = line.partition(":")
            fields[key] = value.strip()
        if fields:
            events.append(fields)
    return events


# ---- system, auth, errors --------------------------------------------------------------------


def test_health_is_open_and_system_endpoints_work(secured: TestClient) -> None:
    bare = TestClient(secured.app)
    assert bare.get("/v1/health").json()["status"] == "ok"  # no key needed
    system = secured.get("/v1/system").json()
    assert {"version", "hardware", "providers", "keys"} <= set(system)
    assert all(isinstance(v, bool) for v in system["keys"].values())  # presence only, no values
    languages = secured.get("/v1/languages").json()
    assert {"code": "ja", "name": "Japanese"} in languages
    assert secured.get("/v1/voices", params={"lang": "es"}).json()[0]["language"] == "es"


def test_api_key_is_enforced_with_problem_json(secured: TestClient) -> None:
    anonymous = TestClient(secured.app)
    response = anonymous.get("/v1/jobs")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith(JSON_PROBLEM)
    assert response.headers["www-authenticate"] == "ApiKey"
    assert response.json()["code"] == "unauthorized"
    wrong = anonymous.get("/v1/jobs", headers={"X-API-Key": "nope"})
    assert wrong.status_code == 401
    assert secured.get("/v1/jobs").status_code == 200
    assert KEY not in response.text


def test_no_key_configured_means_open_loopback(client: TestClient) -> None:
    assert client.get("/v1/jobs").status_code == 200


def test_non_loopback_bind_requires_a_key(settings: Settings) -> None:
    open_api = settings.model_copy()
    open_api.api = open_api.api.model_copy(update={"host": "0.0.0.0"})
    with pytest.raises(ScenshopError) as exc:
        create_app(open_api)
    assert exc.value.code is ErrorCode.INVALID_REQUEST
    open_api.api = open_api.api.model_copy(update={"api_key": SecretStr("k")})
    create_app(open_api)  # allowed with a key


def test_validation_errors_are_problem_json_and_never_echo_input(client: TestClient) -> None:
    response = client.post(
        "/v1/jobs",
        json={"media_id": "x" * 3, "outputs": {"subtitles": True}, "target_lang": "SECRET-XYZ!"},
    )
    assert response.status_code == 422
    assert response.headers["content-type"].startswith(JSON_PROBLEM)
    body = response.json()
    assert body["code"] == "invalid_request"
    assert body["errors"]
    assert "SECRET-XYZ" not in response.text


def test_domain_rules_are_enforced_on_the_api(client: TestClient, tmp_path: Path) -> None:
    media = upload(client, tmp_path)
    cloning_adult = client.post(
        "/v1/jobs",
        json={
            "media_id": media, "outputs": {"dub_audio": True}, "content_rating": "adult",
            "clone_voice": True, "consent_acknowledged": True,
        },
    )  # fmt: skip
    assert cloning_adult.status_code == 422
    no_output = client.post("/v1/jobs", json={"media_id": media, "outputs": {}})
    assert no_output.status_code == 422


def test_unknown_routes_and_ids_are_problem_json(client: TestClient) -> None:
    missing = client.get("/v1/nothing")
    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith(JSON_PROBLEM)
    job = client.get("/v1/jobs/00000000-0000-0000-0000-000000000000")
    assert (job.status_code, job.json()["code"]) == (404, "job_not_found")
    assert client.get("/v1/jobs/not-a-uuid").status_code == 422
    assert (
        client.post("/v1/jobs", json={"media_id": "0" * 32, "outputs": {"subtitles": True}}).json()[
            "code"
        ]
        == "media_not_found"
    )


def test_unexpected_errors_do_not_leak_details(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("secret internals /home/me/file")

    monkeypatch.setattr(app_of(client).state.container.job_manager, "list_jobs", boom)
    quiet = TestClient(client.app, raise_server_exceptions=False)
    response = quiet.get("/v1/jobs")
    assert response.status_code == 500
    assert response.json()["code"] == "internal"
    assert "secret" not in response.text


def test_cors_is_opt_in(make_client: Callable[..., TestClient]) -> None:
    plain = make_client()
    assert (
        "access-control-allow-origin"
        not in plain.get("/v1/health", headers={"Origin": "http://a.test"}).headers
    )
    cors = make_client(cors_origins=["http://app.test"])
    allowed = cors.get("/v1/health", headers={"Origin": "http://app.test"})
    assert allowed.headers["access-control-allow-origin"] == "http://app.test"


# ---- media ---------------------------------------------------------------------------------


def test_upload_get_delete_and_no_server_paths(client: TestClient, tmp_path: Path) -> None:
    media_id = upload(client, tmp_path, "my clip!.wav")
    view = client.get(f"/v1/media/{media_id}").json()
    assert view["filename"] == "my_clip_.wav"
    assert view["source"] == "upload"
    assert "path" not in view
    assert str(tmp_path) not in json.dumps(view)
    assert client.delete(f"/v1/media/{media_id}").status_code == 204
    assert client.get(f"/v1/media/{media_id}").status_code == 404


def test_upload_rejects_empty_oversized_and_hostile_names(
    make_client: Callable[..., TestClient], tmp_path: Path
) -> None:
    small = make_client(max_upload_mb=1)
    empty = small.post("/v1/media", files={"file": ("a.wav", b"", "audio/wav")})
    assert (empty.status_code, empty.json()["code"]) == (422, "invalid_request")
    big = small.post("/v1/media", files={"file": ("a.wav", b"\0" * (2 * 1024 * 1024), "audio/wav")})
    assert (big.status_code, big.json()["code"]) == (413, "upload_too_large")
    leftovers = list(app_of(small).state.media_registry.root.iterdir())
    assert leftovers == []  # the aborted upload was cleaned up
    sneaky = small.post("/v1/media", files={"file": ("../../etc/passwd", b"abc", "text/plain")})
    assert sneaky.status_code == 201
    assert sneaky.json()["filename"] == "passwd"


@pytest.mark.parametrize("media_id", ["../../etc", "..%2F..%2Fetc", "0" * 31, "Z" * 32, "x"])
def test_media_ids_cannot_traverse_the_filesystem(client: TestClient, media_id: str) -> None:
    assert client.get(f"/v1/media/{media_id}").status_code == 404


def test_register_local_path_is_gated_and_never_deletes_the_original(
    make_client: Callable[..., TestClient], tmp_path: Path
) -> None:
    original = tmp_path / "keep.wav"
    original.write_bytes(b"RIFFdata")
    closed = make_client()
    forbidden = closed.post("/v1/media:register", json={"path": str(original)})
    assert (forbidden.status_code, forbidden.json()["code"]) == (403, "forbidden")
    open_ = make_client(allow_local_paths=True)
    missing = open_.post("/v1/media:register", json={"path": str(tmp_path / "nope.wav")})
    assert missing.status_code == 404
    ok = open_.post("/v1/media:register", json={"path": str(original)})
    assert ok.status_code == 201
    assert ok.json()["source"] == "local"
    assert str(original) not in ok.text
    assert open_.delete(f"/v1/media/{ok.json()['id']}").status_code == 204
    assert original.exists()


@pytest.mark.skipif(not __import__("shutil").which("ffmpeg"), reason="ffmpeg not installed")
def test_inspect_with_and_without_language_detection(client: TestClient, tmp_path: Path) -> None:
    media_id = upload(client, tmp_path)
    plain = client.post(f"/v1/media/{media_id}/inspect")
    assert plain.status_code == 200
    assert plain.json()["detection"] is None
    assert plain.json()["info"]["streams"][0]["kind"] == "audio"
    assert "path" not in plain.json()["info"]
    detected = client.post(f"/v1/media/{media_id}/inspect", params={"detect": True}).json()
    assert detected["detection"]["language"] == "ja"
    assert detected["detection"]["provider"] == "fake-stt"


# ---- jobs ----------------------------------------------------------------------------------


def test_job_lifecycle_artifacts_and_range_download(client: TestClient, tmp_path: Path) -> None:
    media_id = upload(client, tmp_path)
    job = create_job(client, media_id)
    assert job["request"]["media_id"] == media_id
    assert "input_path" not in job["request"]
    done = wait_state(client, job["id"], "succeeded", "failed")
    assert done["state"] == "succeeded"
    assert done["progress"] == pytest.approx(1.0)
    names = {a["filename"] for a in done["artifacts"]}
    assert names == {"clip.en.srt", "clip.report.json"}
    assert all("path" not in a for a in done["artifacts"])
    assert str(tmp_path) not in json.dumps(done)
    srt = next(a for a in done["artifacts"] if a["filename"].endswith(".srt"))
    full = client.get(srt["url"])
    assert full.status_code == 200
    assert "-->" in full.text
    assert "attachment" in full.headers["content-disposition"]
    part = client.get(srt["url"], headers={"Range": "bytes=0-4"})
    assert part.status_code == 206
    assert part.content == full.content[:5]
    assert client.get(f"/v1/jobs/{job['id']}/artifacts/nope").json()["code"] == "artifact_not_found"
    listed = client.get("/v1/jobs", params={"state": "succeeded"}).json()
    assert [j["id"] for j in listed] == [job["id"]]
    assert client.get("/v1/jobs", params={"limit": 0}).status_code == 422
    assert client.delete(f"/v1/jobs/{job['id']}").status_code == 204
    assert client.get(f"/v1/jobs/{job['id']}").status_code == 404


def test_artifact_download_never_leaves_the_job_directory(
    client: TestClient, tmp_path: Path
) -> None:
    from scenshop.domain.jobs import Artifact, ArtifactKind

    job = create_job(client, upload(client, tmp_path))
    wait_state(client, job["id"], "succeeded")
    secret = tmp_path / "outside.txt"
    secret.write_text("top secret")
    manager = app_of(client).state.container.job_manager
    stored = manager.get(job["id"])
    stored.artifacts.append(
        Artifact(
            id="evil",
            kind=ArtifactKind.REPORT,
            filename="x.txt",
            path=secret,
            mime_type="text/plain",
        )
    )
    manager.store.update(stored)
    response = client.get(f"/v1/jobs/{job['id']}/artifacts/evil")
    assert response.status_code == 404
    assert "secret" not in response.text


def test_confirmation_flow_and_state_conflicts(client: TestClient, tmp_path: Path) -> None:
    media_id = upload(client, tmp_path)
    job = create_job(client, media_id, auto_confirm=False)
    waiting = wait_state(client, job["id"], "awaiting_confirmation")
    assert waiting["detection"]["language"] == "ja"
    accepted = client.post(f"/v1/jobs/{job['id']}/confirm", json={"source_lang": "ko"})
    assert accepted.status_code == 202
    assert wait_state(client, job["id"], "succeeded")["state"] == "succeeded"
    conflict = client.post(f"/v1/jobs/{job['id']}/confirm")
    assert (conflict.status_code, conflict.json()["code"]) == (409, "job_state_conflict")


def test_cancel_and_resume(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_STEP_DELAY", "0.4")
    job = create_job(client, upload(client, tmp_path))
    wait_state(client, job["id"], "running", "probing")
    assert client.delete(f"/v1/jobs/{job['id']}").status_code == 409  # cancel first
    assert client.post(f"/v1/jobs/{job['id']}/cancel").status_code == 202
    assert wait_state(client, job["id"], "cancelled")["state"] == "cancelled"
    monkeypatch.setenv("SCENSHOP_FAKE_STEP_DELAY", "0")
    assert client.post(f"/v1/jobs/{job['id']}/resume").status_code == 202
    assert wait_state(client, job["id"], "succeeded")["state"] == "succeeded"


# ---- SSE -----------------------------------------------------------------------------------


def stream(client: TestClient, job_id: str, **headers: str) -> str:
    with client.stream("GET", f"/v1/jobs/{job_id}/events", headers=headers) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        return "".join(response.iter_text())


def test_sse_streams_ordered_events_and_resumes_from_last_event_id(
    client: TestClient, tmp_path: Path
) -> None:
    job = create_job(client, upload(client, tmp_path))
    events = parse_sse(stream(client, job["id"]))
    ids = [int(e["id"]) for e in events if "id" in e]
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids) > 5
    kinds = [e["event"] for e in events if "event" in e]
    assert kinds[0] == "state_changed"
    assert "stage_progress" in kinds
    assert "artifact_ready" in kinds
    last_state = json.loads([e["data"] for e in events if e.get("event") == "state_changed"][-1])
    assert last_state["state"] == "succeeded"
    artifact_events = [json.loads(e["data"]) for e in events if e.get("event") == "artifact_ready"]
    assert artifact_events
    assert all("path" not in e["artifact"] and e["artifact"]["url"] for e in artifact_events)
    assert str(tmp_path) not in json.dumps(events)
    # reconnect: only events after the cursor are replayed
    cursor = ids[-3]
    resumed = parse_sse(stream(client, job["id"], **{"Last-Event-ID": str(cursor)}))
    assert [int(e["id"]) for e in resumed if "id" in e] == ids[-2:]
    again = parse_sse(stream(client, job["id"]))  # a finished job replays identically
    assert [int(e["id"]) for e in again if "id" in e] == ids


def test_sse_for_an_unknown_job_is_a_normal_404(client: TestClient) -> None:
    response = client.get("/v1/jobs/00000000-0000-0000-0000-000000000000/events")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith(JSON_PROBLEM)


def test_sse_follows_a_live_job_through_confirmation(client: TestClient, tmp_path: Path) -> None:
    import threading

    job = create_job(client, upload(client, tmp_path), auto_confirm=False)
    seen: list[str] = []

    def reader() -> None:
        with client.stream("GET", f"/v1/jobs/{job['id']}/events") as response:
            seen.extend(
                line.split(":", 1)[1].strip()
                for line in response.iter_lines()
                if line.startswith("event:")
            )

    thread = threading.Thread(target=reader)
    thread.start()
    wait_state(client, job["id"], "awaiting_confirmation")
    client.post(f"/v1/jobs/{job['id']}/confirm")
    thread.join(60)
    assert not thread.is_alive()
    assert "awaiting_confirmation" in seen
    assert seen[-1] == "state_changed"


# ---- contract ------------------------------------------------------------------------------


def test_public_job_schemas_stay_in_sync_with_the_engine_request() -> None:
    engine = set(DubRequest.model_fields) - {"input_path"}
    assert set(JobCreate.model_fields) == (set(DubOptions.model_fields) | {"media_id"})
    assert set(JobRequestView.model_fields) == engine
    assert "input_path" not in JobCreate.model_json_schema()["properties"]


def test_openapi_matches_the_committed_snapshot() -> None:
    """Everything but the version must match; releases bump the version without regenerating."""
    committed_path = Path(__file__).parents[2] / "openapi.json"
    current = generate()
    if not committed_path.exists():
        committed_path.write_text(render(current))
    committed = json.loads(committed_path.read_text())
    committed["info"]["version"] = current["info"]["version"]
    assert committed == current, "openapi.json is stale: run `make openapi`"


def test_operation_ids_are_unique_and_clean() -> None:
    spec = generate()
    ids = [op["operationId"] for item in spec["paths"].values() for op in item.values()]
    assert len(ids) == len(set(ids))
    assert all(i.replace("_", "").isalnum() for i in ids)
    assert {"create_job", "stream_job_events", "upload_media"} <= set(ids)


def test_openapi_has_no_non_empty_array_defaults() -> None:
    """Dart generators emit them as `const [enumValue]`, which does not compile."""
    schemas = generate()["components"]["schemas"]
    offenders = [
        f"{name}.{field}"
        for name, schema in schemas.items()
        for field, prop in schema.get("properties", {}).items()
        if prop.get("type") == "array" and prop.get("default")
    ]
    assert offenders == []


def stage_messages(client: TestClient, job_id: str) -> dict[str, str | None]:
    """Last progress message of each stage across the whole event history."""
    text = client.get(f"/v1/jobs/{job_id}/events").text
    last: dict[str, str | None] = {}
    for event in parse_sse(text):
        data = json.loads(event["data"])
        if data.get("type") == "stage_progress":
            last[data["stage"]] = data.get("message")
    return last


def test_edit_a_translated_line_and_rerender_without_redoing_earlier_stages(
    client: TestClient, tmp_path: Path
) -> None:
    media = upload(client, tmp_path)
    job = create_job(client, media, outputs={"subtitles": True, "dub_audio": True})
    wait_state(client, job["id"], "succeeded")

    lines = client.get(f"/v1/jobs/{job['id']}/transcript").json()["lines"]
    assert lines[0]["source_text"] == "line 0"
    assert lines[0]["text"] == "[en] line 0"

    saved = client.put(
        f"/v1/jobs/{job['id']}/transcript",
        json={"lines": [{"unit_id": lines[0]["unit_id"], "text": "A better line"}]},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["lines"][0]["edited"] is True

    again = client.post(f"/v1/jobs/{job['id']}/rerender", json={"voice": "en-b"})
    assert again.status_code == 202, again.text
    assert again.json()["request"]["voice"] == "en-b"
    wait_state(client, job["id"], "succeeded")

    srt = next(
        a
        for a in client.get(f"/v1/jobs/{job['id']}").json()["artifacts"]
        if a["filename"].endswith(".srt")
    )
    body = client.get(f"/v1/jobs/{job['id']}/artifacts/{srt['id']}").text
    assert "A better line" in body
    last = stage_messages(client, job["id"])
    assert last["transcribe"] == "resumed from checkpoint"  # not recognised again
    assert last["translate"] == "resumed from checkpoint"
    assert last["synthesize"] != "resumed from checkpoint"  # but rendered again


def test_transcript_and_rerender_need_a_finished_job_and_a_known_job(
    client: TestClient, tmp_path: Path
) -> None:
    assert client.get(f"/v1/jobs/{'0' * 8}-0000-0000-0000-{'0' * 12}/transcript").status_code == 404
    media = upload(client, tmp_path)
    job = create_job(client, media, auto_confirm=False)
    wait_state(client, job["id"], "awaiting_confirmation")
    for method, path, body in [
        ("get", "transcript", None),
        ("put", "transcript", {"lines": [{"unit_id": 0, "text": "x"}]}),
        ("post", "rerender", None),
    ]:
        response = client.request(method, f"/v1/jobs/{job['id']}/{path}", json=body)
        assert response.status_code == 409, (path, response.text)
        assert response.json()["code"] == "job_state_conflict"
    client.post(f"/v1/jobs/{job['id']}/cancel")


def test_bad_transcript_edits_are_422_or_400(client: TestClient, tmp_path: Path) -> None:
    job = create_job(client, upload(client, tmp_path))
    wait_state(client, job["id"], "succeeded")
    empty = client.put(f"/v1/jobs/{job['id']}/transcript", json={"lines": []})
    assert empty.status_code == 422
    blank = client.put(
        f"/v1/jobs/{job['id']}/transcript", json={"lines": [{"unit_id": 0, "text": ""}]}
    )
    assert blank.status_code == 422
    unknown = client.put(
        f"/v1/jobs/{job['id']}/transcript", json={"lines": [{"unit_id": 999, "text": "x"}]}
    )
    assert unknown.status_code == 422 or unknown.json()["code"] == "invalid_request"
    assert unknown.status_code in {400, 422}
