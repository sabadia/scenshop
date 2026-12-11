"""Ports for stem separation, time-stretching and speech synthesis."""

from pathlib import Path
from typing import Protocol

from scenshop.domain.audio import SeparationResult, VoiceInfo
from scenshop.domain.dubbing import SynthClip
from scenshop.domain.language import LanguageCode
from scenshop.ports.speech import ProgressFn


class Separator(Protocol):
    name: str

    def separate(self, audio: Path, out_dir: Path, progress: ProgressFn) -> SeparationResult:
        """Split into a vocals stem and a background (music/effects) stem."""
        ...


class TimeStretcher(Protocol):
    name: str

    def stretch(self, src: Path, dst: Path, ratio: float) -> Path:
        """Change duration by ``ratio`` (>1 = slower/longer) preserving pitch."""
        ...


class Synthesizer(Protocol):
    name: str

    def voices(self, language: LanguageCode) -> list[VoiceInfo]: ...

    def synthesize(
        self, text: str, *, voice: str, language: LanguageCode, out_path: Path, unit_id: int
    ) -> SynthClip:
        """Render ``text`` to a WAV clip."""
        ...
