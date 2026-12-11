import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from scenshop.domain.language import LanguageDetection, LanguageScore
from scenshop.domain.transcript import Segment, Transcript, Word
from scenshop.speech.aggregate import aggregate_detections
from scenshop.speech.filters import filter_segments, filter_transcript
from scenshop.speech.windows import (
    Window,
    load_pcm16,
    pick_detection_windows,
    speech_windows,
    write_clip,
)

RATE = 16000


def tone(seconds: float, amp: float = 0.3, freq: float = 220.0) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def noise(seconds: float, amp: float = 0.002) -> np.ndarray:
    rng = np.random.default_rng(0)
    return (amp * rng.standard_normal(int(seconds * RATE))).astype(np.float32)


def write_wav(path: Path, samples: np.ndarray, channels: int = 1) -> Path:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    if channels > 1:
        pcm = np.repeat(pcm, channels)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return path


def seg(i: int, text: str = "hello there", **kw: Any) -> Segment:
    return Segment(id=i, start=i * 3.0, end=i * 3.0 + 2.0, text=text, **kw)


# ---- filters -----------------------------------------------------------------


def test_clean_speech_is_untouched() -> None:
    segments = [
        seg(0, no_speech_prob=0.01, avg_logprob=-0.2),
        seg(1, "second line", avg_logprob=-0.3),
    ]
    kept, report = filter_segments(segments)
    assert [s.text for s in kept] == ["hello there", "second line"]
    assert report.dropped == 0


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"text": "   "}, "empty"),
        ({"text": "♪♪"}, "empty"),
        ({"text": "[Music]"}, "annotation"),
        ({"text": "(sighs)"}, "annotation"),
        ({"text": "blah", "no_speech_prob": 0.9, "avg_logprob": -1.5}, "no_speech"),
        ({"text": "la la la la", "compression_ratio": 3.1}, "repetitive"),
        (
            {"text": "Thank you for watching!", "no_speech_prob": 0.4, "avg_logprob": -0.9},
            "phantom_phrase",
        ),
    ],
)
def test_hallucinations_are_dropped(kwargs: dict, reason: str) -> None:  # type: ignore[type-arg]
    kept, report = filter_segments([Segment(id=0, start=0, end=2, **kwargs)])
    assert kept == []
    assert report.reasons == {reason: 1}


def test_phantom_phrase_is_kept_when_the_model_is_confident() -> None:
    real = seg(0, "Thank you for watching my talk", no_speech_prob=0.01, avg_logprob=-0.1)
    kept, _ = filter_segments([real])
    assert kept == [real]


def test_low_confidence_short_segment_is_dropped() -> None:
    words = [Word(text="uh", start=0, end=0.2, confidence=0.05)]
    kept, report = filter_segments([seg(0, "uh", words=words)])
    assert kept == []
    assert report.reasons == {"low_confidence": 1}


def test_decoding_loops_keep_only_the_first_repeats_and_ids_are_renumbered() -> None:
    segments = [seg(0, "intro"), *[seg(i, "same line") for i in range(1, 7)], seg(7, "outro")]
    kept, report = filter_segments(segments)
    assert [s.text for s in kept] == ["intro", "same line", "same line", "outro"]
    assert [s.id for s in kept] == [0, 1, 2, 3]
    assert report.reasons == {"loop": 4}


def test_filter_transcript_preserves_metadata() -> None:
    t = Transcript(language="ja", segments=[seg(0), seg(1, "[Music]")], provider="x")
    out, report = filter_transcript(t)
    assert (out.language, out.provider, len(out.segments), report.dropped) == ("ja", "x", 1, 1)


# ---- windows -----------------------------------------------------------------


def test_speech_windows_find_tone_bursts_in_noise() -> None:
    audio = np.concatenate([noise(2), tone(3), noise(2), tone(1.5), noise(2)])
    windows = speech_windows(audio, RATE)
    assert len(windows) == 2
    assert windows[0].start == pytest.approx(2.0, abs=0.1)
    assert windows[0].end == pytest.approx(5.0, abs=0.1)
    assert windows[1].duration == pytest.approx(1.5, abs=0.1)


def test_short_pauses_are_merged_and_blips_ignored() -> None:
    audio = np.concatenate([noise(1), tone(1), noise(0.2), tone(1), noise(1), tone(0.1), noise(1)])
    windows = speech_windows(audio, RATE)
    assert len(windows) == 1
    assert windows[0].duration == pytest.approx(2.2, abs=0.15)


def test_pure_silence_has_no_windows() -> None:
    assert speech_windows(np.zeros(RATE * 3, dtype=np.float32), RATE) == []
    assert speech_windows(np.zeros(5, dtype=np.float32), RATE) == []


def test_pick_windows_prefers_the_longest_and_sorts_by_time() -> None:
    windows = [Window(0, 2), Window(10, 40), Window(50, 58), Window(70, 71)]
    picked = pick_detection_windows(windows, 80, count=2, length_s=20)
    assert picked == [Window(10, 30), Window(50, 58)]


def test_pick_windows_falls_back_to_the_middle_without_speech() -> None:
    assert pick_detection_windows([], 100, length_s=20) == [Window(40, 60)]
    assert pick_detection_windows([], 5, length_s=20) == [Window(0, 5)]
    assert pick_detection_windows([], 0) == []


def test_load_and_write_clip_roundtrip(tmp_path: Path) -> None:
    audio = np.concatenate([noise(1), tone(2)])
    path = write_wav(tmp_path / "a.wav", audio)
    samples, rate = load_pcm16(path)
    assert rate == RATE
    assert len(samples) == len(audio)
    clip = write_clip(samples, rate, Window(1.0, 2.0), tmp_path / "sub" / "c.wav")
    clip_samples, _ = load_pcm16(clip)
    assert len(clip_samples) == RATE
    assert float(np.abs(clip_samples).max()) == pytest.approx(0.3, abs=0.01)


def test_stereo_input_uses_the_first_channel(tmp_path: Path) -> None:
    path = write_wav(tmp_path / "s.wav", tone(1), channels=2)
    samples, _ = load_pcm16(path)
    assert len(samples) == RATE


def test_non_16_bit_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "b.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(RATE)
        w.writeframes(b"\x80" * 100)
    with pytest.raises(ValueError, match="16-bit"):
        load_pcm16(path)


# ---- aggregation -------------------------------------------------------------


def det(lang: str, conf: float, alt: str = "ko", alt_p: float = 0.0) -> LanguageDetection:
    return LanguageDetection(
        language=lang,
        confidence=conf,
        alternatives=[LanguageScore(language=alt, probability=alt_p)] if alt_p else [],
    )


def test_aggregate_weights_by_clip_length() -> None:
    out = aggregate_detections(
        [(det("ja", 0.9, "ko", 0.1), 20.0), (det("ko", 0.6, "ja", 0.4), 5.0)], provider="p"
    )
    assert out.language == "ja"
    assert out.confidence == pytest.approx((20 * 0.9 + 5 * 0.4) / 25, abs=1e-3)
    assert out.alternatives[0].language == "ko"
    assert out.speech_seconds == 25.0
    assert out.provider == "p"


def test_aggregate_disagreement_lowers_confidence() -> None:
    agree = aggregate_detections([(det("ja", 0.9), 10), (det("ja", 0.9), 10)])
    split = aggregate_detections([(det("ja", 0.9), 10), (det("ko", 0.9), 10)])
    assert split.confidence < agree.confidence


def test_aggregate_rejects_empty_input() -> None:
    with pytest.raises(ValueError, match="no detections"):
        aggregate_detections([])
