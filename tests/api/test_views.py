"""The API never shows server file paths, even when a tool error quotes one."""

from uuid import uuid4

import pytest

from scenshop.domain.errors import ErrorCode, ErrorInfo
from scenshop.domain.events import JobFailed
from scenshop.interfaces.api.views import public_error, public_event, redact_paths


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "media file not found: /home/me/data/jobs/ab12/work/x.wav",
            "media file not found: <path>",
        ),
        (
            "ffmpeg failed: /srv/x/in.mp4: Invalid data found | Error opening input",
            "ffmpeg failed: <path>: Invalid data found | Error opening input",
        ),
        (r"cannot open C:\Users\me\clip.mp4 now", "cannot open <path> now"),
        ("took 3/4 of the time, ratio a/b", "took 3/4 of the time, ratio a/b"),
        ("language en/ja unsupported", "language en/ja unsupported"),
        ("https://example.com/a/b is down", "https://example.com/a/b is down"),
        ("no path here", "no path here"),
    ],
)
def test_redact_paths(raw: str, expected: str) -> None:
    assert redact_paths(raw) == expected


def test_failed_job_errors_are_redacted_in_views_and_events() -> None:
    info = ErrorInfo(
        code=ErrorCode.TOOL_FAILED,
        message="ffmpeg failed: /data/jobs/1/work/a.wav: bad",
        retryable=False,
    )
    assert "/data" not in (public_error(info) or info).message
    assert public_error(None) is None
    event = JobFailed(job_id=uuid4(), error=info)
    assert "/data" not in str(public_event(event))
