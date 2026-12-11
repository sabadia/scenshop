"""Typed, serializable outputs of each pipeline stage (the checkpoint payloads)."""

from pathlib import Path

from pydantic import BaseModel

from scenshop.domain.dubbing import DubUnit, FitResult, SynthClip, TranslatedUnit
from scenshop.domain.jobs import Artifact
from scenshop.domain.language import LanguageCode, LanguageDetection
from scenshop.domain.media import MediaInfo
from scenshop.domain.transcript import Transcript


class StageOutput(BaseModel):
    """Base class. ``files`` lists artifacts a checkpoint needs on disk to stay valid."""

    files: list[Path] = []


class ProbeOutput(StageOutput):
    media: MediaInfo


class ExtractOutput(StageOutput):
    asr_wav: Path  # 16 kHz mono, for recognition
    hq_wav: Path | None = None  # 48 kHz stereo, for separation/mixing (dub only)


class DetectOutput(StageOutput):
    detection: LanguageDetection
    source_lang: LanguageCode  # confirmed or explicitly requested


class SeparateOutput(StageOutput):
    vocals: Path
    background: Path


class TranscribeOutput(StageOutput):
    transcript: Transcript


class DiarizeOutput(StageOutput):
    transcript: Transcript


class SegmentOutput(StageOutput):
    units: list[DubUnit]


class TranslateOutput(StageOutput):
    units: list[TranslatedUnit]


class SubtitlesOutput(StageOutput):
    artifacts: list[Artifact]


class SynthesizeOutput(StageOutput):
    clips: list[SynthClip]
    voices: dict[str, str]  # speaker -> voice id


class FitOutput(StageOutput):
    clips: list[SynthClip]
    results: list[FitResult]


class MixOutput(StageOutput):
    dub_track: Path
    artifacts: list[Artifact] = []


class MuxOutput(StageOutput):
    artifacts: list[Artifact]
