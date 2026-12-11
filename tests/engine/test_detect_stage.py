"""Language detection stage: speech-only windows, aggregation and the low-confidence rule."""

import wave
from pathlib import Path

import numpy as np
import pytest

from scenshop.adapters.fakes import FakeProviders, build_fake_providers
from scenshop.adapters.fakes.providers import FakeStt
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.language import LanguageDetection
from scenshop.engine.language import detect_language
from scenshop.engine.pipeline import PipelineEngine
from tests.engine.helpers import FixedGate, ListSink, make_ctx

RATE = 16000


def speechlike_wav(path: Path) -> Path:
    t = np.arange(RATE * 4) / RATE
    burst = 0.3 * np.sin(2 * np.pi * 200 * t)
    quiet = 0.001 * np.random.default_rng(1).standard_normal(RATE * 2)
    audio = np.concatenate([quiet, burst, quiet, burst]).astype(np.float32)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((audio * 32767).astype("<i2").tobytes())
    return path


class RecordingStt(FakeStt):
    def __init__(self) -> None:
        super().__init__()
        self.clip_lengths: list[float] = []

    def detect_language(self, audio: Path) -> LanguageDetection:
        with wave.open(str(audio), "rb") as w:
            self.clip_lengths.append(w.getnframes() / w.getframerate())
        return super().detect_language(audio)


def test_detection_runs_on_speech_clips_not_the_whole_file(tmp_path: Path) -> None:
    stt = RecordingStt()
    media = speechlike_wav(tmp_path / "in" / "clip.wav")
    ctx = make_ctx(
        tmp_path, providers=build_fake_providers(FakeProviders(stt=stt)), auto_confirm=True
    )
    assert ctx.media_path == media
    detection = detect_language(stt, media, ctx.work("detect"))
    assert len(stt.clip_lengths) == 2  # two speech bursts, silence skipped
    assert all(1.5 < n < 4.5 for n in stt.clip_lengths)
    assert detection.language == "ja"
    assert detection.speech_seconds > 6


def test_silent_media_still_gets_a_detection_attempt_with_zero_speech(tmp_path: Path) -> None:
    stt = RecordingStt()
    ctx = make_ctx(
        tmp_path, providers=build_fake_providers(FakeProviders(stt=stt)), auto_confirm=True
    )
    detection = detect_language(stt, ctx.media_path, ctx.work("detect"))
    assert len(stt.clip_lengths) == 1
    assert detection.speech_seconds == 0.0


def test_auto_confirm_refuses_a_low_confidence_detection(tmp_path: Path) -> None:
    fakes = FakeProviders(stt=FakeStt(confidence=0.4))
    ctx = make_ctx(tmp_path, fakes=fakes, auto_confirm=True)
    with pytest.raises(ScenshopError) as exc:
        PipelineEngine().run(ctx)
    assert exc.value.code == ErrorCode.LANGUAGE_NOT_DETECTED
    assert "--from" in exc.value.message


def test_low_confidence_goes_to_the_user_when_not_auto_confirmed(tmp_path: Path) -> None:
    gate = FixedGate(answer="ko")
    sink = ListSink()
    ctx = make_ctx(tmp_path, fakes=FakeProviders(stt=FakeStt(confidence=0.4)), gate=gate, sink=sink)
    PipelineEngine().run(ctx)
    assert len(gate.calls) == 1
    assert gate.calls[0].confidence == pytest.approx(0.4, abs=0.01)


def test_hallucinated_segments_are_removed_and_counted(tmp_path: Path) -> None:
    class Noisy(FakeStt):
        def transcribe(self, audio, language, progress):
            t = super().transcribe(audio, language, progress)
            from scenshop.domain.transcript import Segment

            t.segments.append(
                Segment(
                    id=99,
                    start=11,
                    end=12,
                    text="Thanks for watching",
                    no_speech_prob=0.7,
                    avg_logprob=-1.4,
                )
            )
            return t

    ctx = make_ctx(tmp_path, fakes=FakeProviders(stt=Noisy()), auto_confirm=True)
    PipelineEngine().run(ctx)
    assert ctx.notes["transcript_filter"]["dropped"] == 1
    report = (tmp_path / "out" / "clip.report.json").read_text()
    assert "Thanks for watching" not in report
    assert '"transcript_filter"' in report
