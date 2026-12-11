"""Time-stretchers backed by ffmpeg (``rubberband`` filter, ``atempo``) or the rubberband CLI.

``ratio`` is the duration multiplier: ``0.9`` makes the clip 10% shorter. Rubber Band is GPL, so
it is only ever run as a separate process, never linked.
"""

import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ProviderError, ToolError
from scenshop.domain.hardware import HardwareProfile

Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]
ATEMPO_MIN, ATEMPO_MAX = 0.5, 2.0  # per-filter limits that hold on every supported ffmpeg


def _run(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(  # noqa: S603 - fixed argv, no shell
            list(args), capture_output=True, text=True, check=False, timeout=600
        )
    except FileNotFoundError as exc:
        msg = f"required tool not found: {args[0]}"
        raise ToolError(msg, code=ErrorCode.TOOL_MISSING) from exc
    except subprocess.TimeoutExpired as exc:
        msg = f"{Path(args[0]).name} timed out"
        raise ToolError(msg, retryable=True) from exc


def _check_ratio(ratio: float) -> None:
    if ratio <= 0:
        msg = f"stretch ratio must be positive, got {ratio}"
        raise ValueError(msg)


def atempo_chain(tempo: float) -> list[float]:
    """Split ``tempo`` into factors each within atempo's single-filter range."""
    factors: list[float] = []
    while tempo > ATEMPO_MAX:
        factors.append(ATEMPO_MAX)
        tempo /= ATEMPO_MAX
    while tempo < ATEMPO_MIN:
        factors.append(ATEMPO_MIN)
        tempo /= ATEMPO_MIN
    factors.append(tempo)
    return factors


class _FfmpegFilterStretcher:
    name = ""

    def __init__(self, ffmpeg: str = "ffmpeg", runner: Runner = _run) -> None:
        self.ffmpeg = ffmpeg
        self._runner = runner

    def _filter(self, tempo: float) -> str:
        raise NotImplementedError

    def stretch(self, src: Path, dst: Path, ratio: float) -> Path:
        _check_ratio(ratio)
        dst.parent.mkdir(parents=True, exist_ok=True)
        args = [
            self.ffmpeg, "-hide_banner", "-nostdin", "-y", "-v", "error",
            "-i", str(src), "-af", self._filter(1.0 / ratio), "-c:a", "pcm_s16le", str(dst),
        ]  # fmt: skip
        proc = self._runner(args)
        if proc.returncode != 0:
            tail = proc.stderr.strip().splitlines()[-2:]
            msg = f"{self.name} stretch failed: " + " | ".join(tail)
            raise ToolError(msg)
        return dst


class AtempoStretcher(_FfmpegFilterStretcher):
    name = "atempo"

    def _filter(self, tempo: float) -> str:
        return ",".join(f"atempo={f:.5f}" for f in atempo_chain(tempo))


class RubberbandFilterStretcher(_FfmpegFilterStretcher):
    name = "rubberband"

    def _filter(self, tempo: float) -> str:
        return f"rubberband=tempo={tempo:.5f}:pitch=1.0"


class RubberbandCliStretcher:
    name = "rubberband"

    def __init__(self, binary: str = "rubberband", runner: Runner = _run) -> None:
        self.binary = binary
        self._runner = runner

    def stretch(self, src: Path, dst: Path, ratio: float) -> Path:
        _check_ratio(ratio)
        dst.parent.mkdir(parents=True, exist_ok=True)
        # the CLI's -t is a time ratio (output duration / input duration), i.e. our ratio
        proc = self._runner([self.binary, "-q", "-t", f"{ratio:.5f}", str(src), str(dst)])
        if proc.returncode != 0:
            tail = proc.stderr.strip().splitlines()[-2:]
            msg = "rubberband stretch failed: " + " | ".join(tail)
            raise ToolError(msg)
        return dst


def rubberband(
    *, settings: Settings, hardware: HardwareProfile
) -> RubberbandFilterStretcher | RubberbandCliStretcher:
    caps = hardware.ffmpeg
    if caps.has_rubberband_filter and caps.path:
        return RubberbandFilterStretcher(caps.path)
    cli = shutil.which("rubberband")
    if cli:
        return RubberbandCliStretcher(cli)
    msg = "neither an ffmpeg rubberband filter nor the rubberband CLI is available"
    raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)


def atempo(*, settings: Settings, hardware: HardwareProfile) -> AtempoStretcher:
    return AtempoStretcher(hardware.ffmpeg.path or "ffmpeg")
