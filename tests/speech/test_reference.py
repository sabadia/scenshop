"""Reference clip selection (pure) and extraction from a real WAV."""

import wave
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from scenshop.speech.reference import (
    FALLBACK_MIN_S,
    MAX_S,
    Reference,
    Span,
    acceptable_level,
    extract_references,
    rank_references,
)

A, B = "SPEAKER_00", "SPEAKER_01"


def test_prefers_a_clip_near_ten_seconds_from_one_speaker() -> None:
    spans = [Span(0, 4, A), Span(4.2, 8.5, A), Span(8.7, 13.0, A), Span(20, 22, B)]
    ranked = rank_references(spans)
    best = ranked[A][0]
    assert (best.start, best.end) == (4.2, 13.0)  # 8.8 s: the closest to the 10 s target
    assert B not in ranked  # 2 s is too short even for the fallback


def test_a_clip_never_spans_another_speaker() -> None:
    spans = [Span(0, 5, A), Span(5.2, 7, B), Span(7.3, 12.5, A)]
    for refs in rank_references(spans).values():
        for ref in refs:
            others = [s for s in spans if s.speaker != ref.speaker]
            assert not any(s.start < ref.end and s.end > ref.start for s in others)


def test_overlapping_speech_disqualifies_the_overlapped_part() -> None:
    spans = [Span(0, 10, A), Span(4, 6, B)]  # B talks over A in the middle
    refs = rank_references(spans).get(A, [])
    assert all(not (r.start < 6 and r.end > 4) for r in refs)


def test_short_speakers_get_a_flagged_fallback_and_tiny_ones_get_nothing() -> None:
    ranked = rank_references([Span(0, 4, A), Span(10, 10.5, B)])
    assert ranked[A][0].short
    assert B not in ranked


def test_unknown_speakers_break_runs_and_are_never_references() -> None:
    spans = [Span(0, 4, A), Span(4.1, 5, None), Span(5.2, 9, A)]
    ranked = rank_references(spans)
    assert all(r.end <= 4 or r.start >= 5.2 for r in ranked[A])


def test_level_check_rejects_silence_and_clipping() -> None:
    t = np.arange(16000) / 16000
    assert acceptable_level(0.3 * np.sin(2 * np.pi * 220 * t))
    assert not acceptable_level(np.zeros(16000))
    assert not acceptable_level(1e-4 * np.sin(2 * np.pi * 220 * t))
    assert not acceptable_level(np.clip(5 * np.sin(2 * np.pi * 220 * t), -1, 1))
    assert not acceptable_level(np.array([]))


def write_tone(path: Path, seconds: float, amplitude_by_second: dict[int, float]) -> None:
    rate = 16000
    t = np.arange(int(rate * seconds)) / rate
    amp = np.array([amplitude_by_second.get(int(x), 0.3) for x in t])
    data = (amp * np.sin(2 * np.pi * 200 * t) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())


def test_extraction_skips_unusable_candidates_and_writes_a_clip(tmp_path: Path) -> None:
    vocals = tmp_path / "vocals.wav"
    write_tone(vocals, 30, dict.fromkeys(range(0, 8), 0.0))  # first 8 s are silent
    spans = [Span(0, 8, A), Span(10, 18, A)]
    out = extract_references(vocals, spans, tmp_path / "refs")
    path, ref = out[A]
    assert ref.start >= 10  # the silent candidate was rejected
    assert path.is_file()
    with wave.open(str(path)) as w:
        assert w.getnframes() / w.getframerate() == pytest.approx(ref.duration, abs=0.01)


def test_speakers_with_only_bad_audio_are_omitted(tmp_path: Path) -> None:
    vocals = tmp_path / "vocals.wav"
    write_tone(vocals, 12, dict.fromkeys(range(12), 0.0))
    assert extract_references(vocals, [Span(0, 10, A)], tmp_path / "refs") == {}


@st.composite
def timelines(draw: st.DrawFn) -> list[Span]:
    t, spans = 0.0, []
    for _ in range(draw(st.integers(1, 12))):
        start = t + draw(st.floats(0.0, 2.0))
        end = start + draw(st.floats(0.3, 9.0))
        spans.append(Span(start, end, draw(st.sampled_from([A, B, None]))))
        t = end - draw(st.floats(0.0, 0.4))  # allow slight overlaps
    return spans


@given(timelines())
def test_ranking_invariants(spans: list[Span]) -> None:
    ranked = rank_references(spans)
    for speaker, refs in ranked.items():
        assert speaker is not None
        assert refs == rank_references(spans)[speaker]  # deterministic
        for ref in refs:
            assert FALLBACK_MIN_S <= ref.duration <= MAX_S + 1e-9
            assert not any(
                s.speaker != speaker and s.start < ref.end and s.end > ref.start for s in spans
            )
        full = [r for r in refs if not r.short]
        if full:
            assert not refs[0].short  # a full-length clip always outranks a short one


def test_reference_properties() -> None:
    assert Reference(A, 0, 3).short
    assert not Reference(A, 0, 7).short
