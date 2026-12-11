"""Small audio-related models used by ports."""

from pathlib import Path

from pydantic import BaseModel


class SeparationResult(BaseModel):
    vocals: Path
    background: Path


class VoiceInfo(BaseModel):
    id: str
    language: str
    gender: str | None = None
    name: str | None = None


class TimelineClip(BaseModel):
    """A synthesized clip placed on the dub timeline."""

    path: Path
    start_s: float
    gain_db: float = 0.0
