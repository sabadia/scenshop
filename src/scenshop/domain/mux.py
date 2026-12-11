"""Muxing and loudness models."""

from pathlib import Path

from pydantic import BaseModel

from scenshop.domain.language import LanguageCode


class SubtitleTrack(BaseModel):
    path: Path
    language: LanguageCode
    title: str | None = None
    default: bool = False


class MuxSpec(BaseModel):
    """Assemble the final container: copy video, add dub and/or subtitle tracks."""

    media: Path
    output: Path
    dub_audio: Path | None = None
    dub_language: LanguageCode | None = None
    keep_original_audio: bool = True
    subtitles: list[SubtitleTrack] = []
    audio_bitrate: str = "192k"


class LoudnessReport(BaseModel):
    target_lufs: float
    input_lufs: float
    input_true_peak: float
    input_lra: float
