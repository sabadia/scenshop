"""Fake providers. Tunable through constructor args or ``SCENSHOP_FAKE_*`` env vars.

Env knobs (used by process-level tests):
- ``SCENSHOP_FAKE_STEP_DELAY``: seconds slept per cooperative progress tick.
- ``SCENSHOP_FAKE_HANG``: stage keyword (``transcribe``) that blocks without cooperating,
  to exercise hard cancellation.
- ``SCENSHOP_FAKE_FAIL``: stage keyword that raises a provider error.
"""

import os
import shutil
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from scenshop.adapters.fakes.wav import wav_duration, write_silence
from scenshop.domain.audio import SeparationResult, TimelineClip, VoiceInfo
from scenshop.domain.dubbing import DubUnit, SynthClip, TranslatedUnit
from scenshop.domain.errors import ErrorCode, MediaError, ProviderError
from scenshop.domain.jobs import ContentRating
from scenshop.domain.language import LanguageCode, LanguageDetection, LanguageScore
from scenshop.domain.media import MediaInfo, Stream, StreamKind
from scenshop.domain.mux import LoudnessReport, MuxSpec
from scenshop.domain.transcript import Segment, Speaker, Transcript, Word
from scenshop.ports.providers import Providers
from scenshop.ports.speech import ProgressFn

SEGMENT_S = 2.5
GAP_S = 0.5


def _delay() -> float:
    return float(os.environ.get("SCENSHOP_FAKE_STEP_DELAY", "0") or 0)


def _hang(stage: str) -> None:
    if os.environ.get("SCENSHOP_FAKE_HANG") == stage:
        time.sleep(3600)  # deliberately uncooperative


def _fail(stage: str) -> None:
    if os.environ.get("SCENSHOP_FAKE_FAIL") == stage:
        msg = f"injected failure in {stage}"
        raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)


def _ticks(progress: ProgressFn, n: int = 5) -> None:
    for i in range(1, n + 1):
        time.sleep(_delay())
        progress(i / n, None)


class FakeToolkit:
    """Handles WAV files only; produces text placeholders for containers."""

    def probe(self, path: Path) -> MediaInfo:
        if not path.is_file():
            msg = f"file not found: {path.name}"
            raise MediaError(msg, code=ErrorCode.MEDIA_NOT_FOUND)
        try:
            duration = wav_duration(path)
        except Exception as exc:
            msg = "fake toolkit can only read WAV files"
            raise MediaError(msg) from exc
        return MediaInfo(
            path=path,
            container="wav",
            duration_s=duration,
            size_bytes=path.stat().st_size,
            streams=[
                Stream(
                    index=0,
                    kind=StreamKind.AUDIO,
                    codec="pcm_s16le",
                    channels=1,
                    sample_rate=16000,
                    duration_s=duration,
                    default=True,
                )
            ],
        )

    def extract_audio(
        self,
        src: Path,
        dst: Path,
        *,
        stream_index: int | None = None,
        sample_rate: int = 16000,
        channels: int = 1,
        start_s: float | None = None,
        duration_s: float | None = None,
    ) -> Path:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        return dst

    def loudnorm(self, src: Path, dst: Path, *, target_lufs: float = -16.0) -> LoudnessReport:
        shutil.copyfile(src, dst)
        return LoudnessReport(
            target_lufs=target_lufs, input_lufs=-20.0, input_true_peak=-3.0, input_lra=5.0
        )

    def mix_dub(
        self,
        clips: list[TimelineClip],
        duration_s: float,
        dst: Path,
        *,
        background: Path | None = None,
        original_vocals: Path | None = None,
        dub_windows: list[tuple[float, float]] | None = None,
        original_bleed_db: float = -18.0,
        duck_background: bool = True,
        work_dir: Path,
    ) -> Path:
        _hang("mix")
        end = max([c.start_s + wav_duration(c.path) for c in clips], default=0.0)
        return write_silence(dst, max(duration_s, end))

    def encode_audio(self, src: Path, dst: Path, *, bitrate: str = "192k") -> Path:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        return dst

    def mux(self, spec: MuxSpec) -> Path:
        spec.output.parent.mkdir(parents=True, exist_ok=True)
        spec.output.write_text(spec.model_dump_json(), encoding="utf-8")
        return spec.output


@dataclass
class FakeStt:
    name: str = "fake-stt"
    language: str = "ja"
    confidence: float = 0.97
    speakers: int = 1

    def detect_language(self, audio: Path) -> LanguageDetection:
        _fail("detect")
        return LanguageDetection(
            language=self.language,
            confidence=self.confidence,
            alternatives=[
                LanguageScore(language="ko", probability=round((1 - self.confidence) / 2, 4))
            ],
            provider=self.name,
        )

    def transcribe(
        self, audio: Path, language: LanguageCode | None, progress: ProgressFn
    ) -> Transcript:
        _fail("transcribe")
        _hang("transcribe")
        _ticks(progress)
        duration = wav_duration(audio)
        segments: list[Segment] = []
        t = 0.0
        while t + SEGMENT_S <= duration + 1e-6:
            i = len(segments)
            segments.append(
                Segment(
                    id=i,
                    start=t,
                    end=t + SEGMENT_S,
                    text=f"line {i}",
                    words=[Word(text=f"line{i}", start=t, end=t + SEGMENT_S)],
                    speaker=f"S{i % self.speakers}" if self.speakers > 1 else None,
                )
            )
            t += SEGMENT_S + GAP_S
        return Transcript(
            language=language or self.language,
            segments=segments,
            speakers=[
                Speaker(id=f"S{i}") for i in range(self.speakers if self.speakers > 1 else 0)
            ],
            provider=self.name,
        )


@dataclass
class FakeSeparator:
    name: str = "fake-separator"

    def separate(self, audio: Path, out_dir: Path, progress: ProgressFn) -> SeparationResult:
        _hang("separate")
        _ticks(progress)
        out_dir.mkdir(parents=True, exist_ok=True)
        vocals, background = out_dir / "vocals.wav", out_dir / "background.wav"
        shutil.copyfile(audio, vocals)
        write_silence(background, wav_duration(audio))
        return SeparationResult(vocals=vocals, background=background)


@dataclass
class FakeTranslator:
    name: str = "fake-translator"
    refuse_ids: frozenset[int] = field(default_factory=frozenset)
    expansion: float = 1.0  # >1 makes translations longer than the source

    def translate(
        self,
        units: list[DubUnit],
        *,
        source: LanguageCode,
        target: LanguageCode,
        rating: ContentRating,
        max_chars: Mapping[int, int] | None,
        progress: ProgressFn,
        glossary: Mapping[str, str] | None = None,
    ) -> list[TranslatedUnit]:
        _fail("translate")
        _ticks(progress)
        out: list[TranslatedUnit] = []
        for u in units:
            text = f"[{target}] {u.text}" * max(int(self.expansion), 1)
            if max_chars and u.id in max_chars:
                text = text[: max_chars[u.id]]
            out.append(
                TranslatedUnit(
                    unit_id=u.id,
                    text=text,
                    max_chars=(max_chars or {}).get(u.id),
                    refused=u.id in self.refuse_ids,
                )
            )
        return out

    def shorten(
        self,
        text: str,
        *,
        language: LanguageCode,
        max_chars: int,
        rating: ContentRating,
    ) -> str | None:
        return text[:max_chars]


@dataclass
class FakeSynthesizer:
    name: str = "fake-tts"
    chars_per_second: float = 15.0

    def voices(self, language: LanguageCode) -> list[VoiceInfo]:
        return [
            VoiceInfo(id=f"{language}-a", language=language),
            VoiceInfo(id=f"{language}-b", language=language),
        ]

    def synthesize(
        self,
        text: str,
        *,
        voice: str,
        language: LanguageCode,
        out_path: Path,
        unit_id: int,
    ) -> SynthClip:
        _fail("synthesize")
        _hang("synthesize")
        time.sleep(_delay())
        duration = max(len(text) / self.chars_per_second, 0.2)
        write_silence(out_path, duration)
        return SynthClip(
            unit_id=unit_id, path=out_path, duration_s=duration, voice=voice, provider=self.name
        )


@dataclass
class FakeStretcher:
    name: str = "fake-stretch"

    def stretch(self, src: Path, dst: Path, ratio: float) -> Path:
        return write_silence(dst, wav_duration(src) * ratio)


@dataclass
class FakeProviders:
    stt: FakeStt = field(default_factory=FakeStt)
    separator: FakeSeparator = field(default_factory=FakeSeparator)
    translator: FakeTranslator = field(default_factory=FakeTranslator)
    synthesizer: FakeSynthesizer = field(default_factory=FakeSynthesizer)
    stretcher: FakeStretcher = field(default_factory=FakeStretcher)
    toolkit: FakeToolkit = field(default_factory=FakeToolkit)

    def providers(self, *, separation: bool = True) -> Providers:
        return Providers(
            toolkit=self.toolkit,
            stt=self.stt,
            separator=self.separator if separation else None,
            translator=self.translator,
            synthesizer=self.synthesizer,
            stretcher=self.stretcher,
        )


def build_fake_providers(
    fakes: FakeProviders | None = None, *, separation: bool = True
) -> Providers:
    return (fakes or FakeProviders()).providers(separation=separation)
