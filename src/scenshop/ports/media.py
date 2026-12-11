"""Port for container-level media operations (probe, extract, normalize, mux)."""

from pathlib import Path
from typing import Protocol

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

    def mux(self, spec: MuxSpec) -> Path:
        """Build the output container, copying video without re-encoding."""
        ...
