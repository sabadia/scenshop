"""Untrusted media must not make ffmpeg or ffprobe reach the network (SSRF)."""

import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from scenshop.adapters.media.ffmpeg import SAFE_INPUT, FfmpegToolkit, media_input
from scenshop.domain.errors import ScenshopError

pytestmark = pytest.mark.skipif(shutil.which("ffprobe") is None, reason="ffmpeg not installed")


class _Spy(BaseHTTPRequestHandler):
    hits: list[str] = []  # noqa: RUF012 - shared by design, one server per test

    def do_GET(self) -> None:
        self.hits.append(self.path)
        self.send_response(404)
        self.end_headers()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - quiet test output
        pass


@pytest.fixture
def spy() -> object:
    handler = type("Handler", (_Spy,), {"hits": []})
    server = HTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, handler.hits  # type: ignore[attr-defined]
    server.shutdown()
    server.server_close()


def playlist(tmp_path: Path, port: int) -> Path:
    path = tmp_path / "evil.m3u8"
    path.write_text(
        f"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nhttp://127.0.0.1:{port}/seg.ts\n#EXT-X-ENDLIST\n"
    )
    return path


def test_a_playlist_pointing_at_the_network_is_not_followed(tmp_path: Path, spy) -> None:  # type: ignore[no-untyped-def]
    server, hits = spy
    evil = playlist(tmp_path, server.server_address[1])

    # control: without the whitelist this ffprobe build does follow the playlist
    subprocess.run(
        ["ffprobe", "-v", "error", str(evil)], capture_output=True, timeout=30, check=False
    )
    if not hits:
        pytest.skip("this ffprobe build does not fetch http playlist entries")
    hits.clear()

    with pytest.raises(ScenshopError):
        FfmpegToolkit().probe(evil)
    assert hits == []

    with pytest.raises(ScenshopError):
        FfmpegToolkit().extract_audio(evil, tmp_path / "out.wav")
    assert hits == []


def test_media_inputs_are_restricted_to_the_file_protocol() -> None:
    path = Path("x") / "in.mp4"
    assert media_input(path) == [*SAFE_INPUT, "-i", str(path)]
    assert SAFE_INPUT == ("-protocol_whitelist", "file")
