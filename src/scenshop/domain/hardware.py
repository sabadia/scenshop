"""Hardware capability models. Probing lives in ``scenshop.hardware``."""

from enum import StrEnum

from pydantic import BaseModel, Field


class Accelerator(StrEnum):
    CUDA = "cuda"
    MPS = "mps"  # PyTorch Metal backend
    MLX = "mlx"  # Apple MLX
    CPU = "cpu"


class GpuInfo(BaseModel):
    name: str
    vram_mb: int | None = None
    backend: Accelerator


class FfmpegCapabilities(BaseModel):
    path: str | None = None
    ffprobe_path: str | None = None
    version: str | None = None
    hwaccels: list[str] = []
    video_encoders: list[str] = []  # hardware encoders that passed a trial encode
    has_rubberband_filter: bool = False
    has_loudnorm_filter: bool = False
    has_subtitles_mov_text: bool = True

    @property
    def available(self) -> bool:
        return self.path is not None and self.ffprobe_path is not None


class HardwareProfile(BaseModel):
    system: str
    machine: str
    cpu_count: int
    ram_gb: float | None = None
    gpus: list[GpuInfo] = []
    accelerators: list[Accelerator] = Field(default_factory=lambda: [Accelerator.CPU])
    onnx_providers: list[str] = []
    torch_version: str | None = None
    ffmpeg: FfmpegCapabilities = FfmpegCapabilities()

    @property
    def preferred_accelerator(self) -> Accelerator:
        for acc in (Accelerator.CUDA, Accelerator.MLX, Accelerator.MPS):
            if acc in self.accelerators:
                return acc
        return Accelerator.CPU

    @property
    def vram_mb(self) -> int | None:
        sizes = [g.vram_mb for g in self.gpus if g.vram_mb]
        return max(sizes) if sizes else None
