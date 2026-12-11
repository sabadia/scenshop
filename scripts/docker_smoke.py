"""Smoke test for a running container: health, inspect and a subtitles job (stdlib only).

usage: python scripts/docker_smoke.py http://127.0.0.1:8765 <api-key>
The container must run with SCENSHOP_FAKE_PROVIDERS=true so no models or keys are needed.
"""

import io
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
import wave


def call(method: str, url: str, key: str, body: bytes | None = None, ctype: str | None = None):
    req = urllib.request.Request(url, data=body, method=method, headers={"X-API-Key": key})
    if ctype:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def silence_wav(seconds: int = 6) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000 * seconds)
    return buf.getvalue()


def multipart(name: str, data: bytes) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    head = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
    body = (
        head.encode()
        + b"Content-Type: audio/wav\r\n\r\n"
        + data
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return body, f"multipart/form-data; boundary={boundary}"


def main(base: str, key: str) -> None:
    status, body = call("GET", f"{base}/v1/health", key)
    assert status == 200, (status, body)
    print("health ok:", json.loads(body))

    status, _ = call("GET", f"{base}/v1/jobs", "wrong-key")
    assert status == 401, f"API key not enforced ({status})"

    payload, ctype = multipart("smoke.wav", silence_wav())
    status, body = call("POST", f"{base}/v1/media", key, payload, ctype)
    assert status == 201, (status, body)
    media_id = json.loads(body)["id"]

    status, body = call("POST", f"{base}/v1/media/{media_id}/inspect", key)
    assert status == 200, (status, body)  # needs ffprobe inside the image
    assert json.loads(body)["info"]["streams"], body
    print("inspect ok")

    request = {"media_id": media_id, "outputs": {"subtitles": True}, "auto_confirm": True}
    status, body = call(
        "POST", f"{base}/v1/jobs", key, json.dumps(request).encode(), "application/json"
    )
    assert status == 202, (status, body)
    job_id = json.loads(body)["id"]

    deadline = time.monotonic() + 120
    while True:
        status, body = call("GET", f"{base}/v1/jobs/{job_id}", key)
        job = json.loads(body)
        if job["state"] in {"succeeded", "failed", "cancelled"}:
            break
        assert time.monotonic() < deadline, f"job stuck in {job['state']}"
        time.sleep(0.5)
    assert job["state"] == "succeeded", job
    srt = next(a for a in job["artifacts"] if a["filename"].endswith(".srt"))
    status, body = call("GET", f"{base}{srt['url']}", key)
    assert status == 200, status
    assert b"-->" in body, body[:200]
    print("subtitles job ok:", srt["filename"])


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"), sys.argv[2])
