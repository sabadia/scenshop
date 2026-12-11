"""Ports for stem separation, time-stretching and speech synthesis."""

from pathlib import Path
from typing import Protocol, runtime_checkable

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


@runtime_checkable
class VoiceCloning(Protocol):
    """A synthesizer that can build a voice from a short reference recording.

    Cloned voices are temporary: the engine deletes every voice it created when the job ends.
    """

    def clone_voice(self, reference: Path, *, name: str) -> str:
        """Create a voice from ``reference`` and return its id."""
        ...

    def delete_voice(self, voice_id: str) -> None:
        """Remove a voice created by :meth:`clone_voice`."""
        ...
