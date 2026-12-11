"""Port for container-level media operations (probe, extract, normalize, mix, mux)."""

from pathlib import Path
from typing import Protocol

from scenshop.domain.audio import TimelineClip
from scenshop.domain.media import MediaInfo
from scenshop.domain.mux import LoudnessReport, MuxSpec


class MediaToolkit(Protocol):
    def probe(self, path: Path) -> MediaInfo:
        """Inspect a media file. Raises ``MediaError`` or ``ToolError``."""
        ...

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
        """Decode one audio stream to 16-bit PCM WAV."""
        ...

    def loudnorm(self, src: Path, dst: Path, *, target_lufs: float = -16.0) -> LoudnessReport:
        """Two-pass EBU R128 normalization."""
        ...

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
        """Place clips on a timeline of ``duration_s`` and mix with the background stem.

        ``original_vocals`` is kept audible *outside* ``dub_windows`` (laughs, breaths and any
        untranslated speech survive) and attenuated by ``original_bleed_db`` inside them.
        """
        ...

    def encode_audio(self, src: Path, dst: Path, *, bitrate: str = "192k") -> Path:
        """Encode audio to the codec implied by ``dst``'s extension."""
        ...

    def mux(self, spec: MuxSpec) -> Path:
        """Build the output container, copying video without re-encoding."""
        ...
