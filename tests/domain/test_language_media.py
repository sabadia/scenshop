from typing import Any

import pytest
from pydantic import ValidationError

from scenshop.domain.language import LanguageDetection, normalize_language
from scenshop.domain.media import MediaInfo, Stream, StreamKind


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("en", "en"), ("EN-us", "en"), (" pt_BR ", "pt"), ("zh-Hans", "zh"), ("fil", "fil")],
)
def test_normalize_language(raw: str, expected: str) -> None:
    assert normalize_language(raw) == expected


@pytest.mark.parametrize("bad", ["", "e", "english", "12", "e n"])
def test_normalize_language_rejects(bad: str) -> None:
    with pytest.raises(ValueError, match="ISO 639"):
        normalize_language(bad)


def test_detection_normalizes_and_bounds_confidence() -> None:
    d = LanguageDetection(language="DE-at", confidence=0.93)
    assert d.language == "de"
    with pytest.raises(ValidationError):
        LanguageDetection(language="de", confidence=1.5)


def _stream(index: int, kind: StreamKind, **kw: Any) -> Stream:
    return Stream(index=index, kind=kind, **kw)


def test_media_primary_audio_prefers_default() -> None:
    info = MediaInfo(
        path="a.mkv",
        container="matroska",
        streams=[
            _stream(0, StreamKind.VIDEO),
            _stream(1, StreamKind.AUDIO, language="eng"),
            _stream(2, StreamKind.AUDIO, language="jpn", default=True),
        ],
    )
    assert info.primary_audio is not None
    assert info.primary_audio.index == 2
    assert info.has_video


def test_media_without_audio_and_cover_art_is_not_video() -> None:
    info = MediaInfo(
        path="a.mp3",
        container="mp3",
        streams=[_stream(0, StreamKind.VIDEO, attached_pic=True)],
    )
    assert info.primary_audio is None
    assert not info.has_video
