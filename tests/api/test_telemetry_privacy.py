"""The real API app must not leak request content through Logfire, even on errors (ADR 0005)."""

import json

from fastapi.testclient import TestClient
from logfire.testing import CaptureLogfire

SECRET = "THE-DIALOGUE-NEVER-LEAVES"
JOB = "00000000-0000-0000-0000-000000000000"


def _telemetry(capfire: CaptureLogfire) -> str:
    return json.dumps(
        [
            capfire.exporter.exported_spans_as_dict(parse_json_attributes=True),
            capfire.log_exporter.exported_logs_as_dicts(),
        ],
        default=str,
    )


def test_rejected_and_failed_requests_send_no_content_to_logfire(
    client: TestClient, capfire: CaptureLogfire
) -> None:
    # bodies that fail validation (422) or address an unknown job (404)
    bad = {"edits": [{"id": 1, "text": SECRET * 400}]}  # far over the 2000-character limit
    assert client.put(f"/v1/jobs/{JOB}/transcript", json=bad).status_code in {404, 422}
    assert client.put(f"/v1/jobs/{JOB}/transcript", json={"edits": SECRET}).status_code in {
        404,
        422,
    }

    text = _telemetry(capfire)
    assert SECRET not in text
    spans = capfire.exporter.exported_spans_as_dict(parse_json_attributes=True)
    requests = [s for s in spans if s["name"] == "http {method}"]
    assert requests
    assert all("http.route" in s["attributes"] for s in requests)


def test_fastapis_own_telemetry_is_off(client: TestClient, capfire: CaptureLogfire) -> None:
    client.get("/v1/health")
    spans = capfire.exporter.exported_spans_as_dict(parse_json_attributes=True)
    names = {s["name"] for s in spans if not s["name"].startswith("HTTP Request")}  # test client
    assert names <= {"http {method}"}


def test_an_unhandled_error_in_the_real_app_sends_no_exception_text(
    client: TestClient, capfire: CaptureLogfire
) -> None:
    from tests.api.conftest import app_of

    app = app_of(client)

    def crash() -> None:
        msg = f"provider said {SECRET}"
        raise RuntimeError(msg)

    app.add_api_route("/crash", crash)
    crashing = TestClient(app, raise_server_exceptions=False)
    assert crashing.get("/crash").status_code == 500

    assert SECRET not in _telemetry(capfire)
    spans = capfire.exporter.exported_spans_as_dict(parse_json_attributes=True)
    request = next(s for s in spans if s["name"] == "http {method}")
    assert request["attributes"]["http.status_code"] == 500
