"""Runtime hardware capability probing.

Every external interaction goes through an injectable seam (``Runner`` for
subprocesses, ``ModuleLoader`` for optional ML libraries) so the parsing and
decision logic is testable from recorded output.
"""

import contextlib
import importlib
import importlib.util
import os
import platform
import re
import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from scenshop.domain.hardware import (
    Accelerator,
    FfmpegCapabilities,
    GpuInfo,
    HardwareProfile,
)


@dataclass(frozen=True)
class RunResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""


Runner = Callable[[Sequence[str], float], RunResult]
ModuleLoader = Callable[[str], Any | None]
_Which = Callable[[str], str | None]

HW_ENCODER_MARKERS = ("videotoolbox", "nvenc", "qsv", "vaapi", "amf")


def default_runner(args: Sequence[str], timeout: float) -> RunResult:
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            list(args), capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return RunResult(returncode=127, stderr=str(exc))
    return RunResult(proc.returncode, proc.stdout, proc.stderr)


def default_loader(name: str) -> Any | None:
    """Import an optional module, or return ``None`` if missing or broken."""
    try:
        if importlib.util.find_spec(name.split(".")[0]) is None:
            return None
        return importlib.import_module(name)
    except Exception:
        return None


# ---- ffmpeg output parsing -------------------------------------------------


def parse_version(text: str) -> str | None:
    m = re.search(r"version\s+(\S+)", text)
    return m.group(1) if m else None


def parse_hwaccels(text: str) -> list[str]:
    lines = text.splitlines()
    try:
        start = next(
            i for i, ln in enumerate(lines) if ln.lower().startswith("hardware acceleration")
        )
    except StopIteration:
        return []
    return [ln.strip() for ln in lines[start + 1 :] if ln.strip()]


def parse_video_encoders(text: str) -> list[str]:
    """Names of video encoders (flag column starts with ``V``)."""
    return re.findall(r"^\s*V\S*\s+(\S+)", text, flags=re.MULTILINE)


def hardware_encoders(encoders: list[str]) -> list[str]:
    return [e for e in encoders if any(marker in e for marker in HW_ENCODER_MARKERS)]


def parse_filters(text: str) -> set[str]:
    return set(re.findall(r"^\s*\S+\s+(\S+)\s+\S*->\S*\s", text, flags=re.MULTILINE))


def _trial_args(encoder: str) -> list[str]:
    base = ["-hide_banner", "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x256:d=0.5:r=10"]
    if "qsv" in encoder:
        base = ["-init_hw_device", "qsv=hw", "-filter_hw_device", "hw", *base[:0], *base]
        return [
            *base,
            "-vf",
            "hwupload=extra_hw_frames=64,format=qsv",
            "-c:v",
            encoder,
            "-f",
            "null",
            "-",
        ]
    if "vaapi" in encoder:
        return [
            "-vaapi_device", "/dev/dri/renderD128", *base,
            "-vf", "format=nv12,hwupload", "-c:v", encoder, "-f", "null", "-",
        ]  # fmt: skip
    return [*base, "-c:v", encoder, "-f", "null", "-"]


def probe_ffmpeg(
    runner: Runner = default_runner,
    which: _Which = shutil.which,
    *,
    trial_encode: bool = True,
) -> FfmpegCapabilities:
    ffmpeg = which("ffmpeg")
    ffprobe = which("ffprobe")
    if ffmpeg is None:
        return FfmpegCapabilities(path=None, ffprobe_path=ffprobe)

    version_out = runner([ffmpeg, "-hide_banner", "-version"], 10)
    hwaccels = parse_hwaccels(runner([ffmpeg, "-hide_banner", "-hwaccels"], 10).stdout)
    encoders_out = runner([ffmpeg, "-hide_banner", "-encoders"], 10).stdout
    filters = parse_filters(runner([ffmpeg, "-hide_banner", "-filters"], 10).stdout)

    candidates = hardware_encoders(parse_video_encoders(encoders_out)) if trial_encode else []
    working = [e for e in candidates if runner([ffmpeg, *_trial_args(e)], 20).returncode == 0]

    return FfmpegCapabilities(
        path=ffmpeg,
        ffprobe_path=ffprobe,
        version=parse_version(version_out.stdout),
        hwaccels=hwaccels,
        video_encoders=working,
        has_rubberband_filter="rubberband" in filters,
        has_loudnorm_filter="loudnorm" in filters,
    )


# ---- ML runtimes -----------------------------------------------------------


def _windows_ram_gb() -> float | None:
    import ctypes

    class _Mem(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
            ("total_phys", ctypes.c_ulonglong), ("avail_phys", ctypes.c_ulonglong),
            ("total_page", ctypes.c_ulonglong), ("avail_page", ctypes.c_ulonglong),
            ("total_virt", ctypes.c_ulonglong), ("avail_virt", ctypes.c_ulonglong),
            ("avail_ext", ctypes.c_ulonglong),
        ]  # fmt: skip

    mem = _Mem()
    mem.length = ctypes.sizeof(_Mem)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))  # ty: ignore[missing-attribute]
    return round(mem.total_phys / 1024**3, 1)


def total_ram_gb() -> float | None:
    with contextlib.suppress(OSError, ValueError, AttributeError):
        if hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names:
            return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3, 1)
        if platform.system() == "Windows":
            return _windows_ram_gb()
    return None


def parse_nvidia_smi(text: str) -> list[GpuInfo]:
    gpus = []
    for line in text.strip().splitlines():
        name, _, mem = line.rpartition(",")
        if not name:
            continue
        mem = mem.strip()
        gpus.append(
            GpuInfo(
                name=name.strip(),
                vram_mb=int(mem) if mem.isdigit() else None,
                backend=Accelerator.CUDA,
            )
        )
    return gpus


def _torch_cuda_gpus(torch: Any) -> list[GpuInfo]:
    gpus = []
    for i in range(torch.cuda.device_count()):
        props = torch.cuda.get_device_properties(i)
        gpus.append(
            GpuInfo(
                name=props.name,
                vram_mb=int(props.total_memory / 1024**2),
                backend=Accelerator.CUDA,
            )
        )
    return gpus


def detect_cuda(
    torch: Any, ct2: Any, onnx_providers: list[str], runner: Runner, which: _Which
) -> tuple[bool, list[GpuInfo]]:
    """CUDA is usable if torch, CTranslate2 or onnxruntime can see a device."""
    cuda = False
    gpus: list[GpuInfo] = []
    if torch is not None:
        with contextlib.suppress(Exception):
            cuda = bool(torch.cuda.is_available())
            if cuda:
                gpus = _torch_cuda_gpus(torch)
    if not cuda and ct2 is not None:
        with contextlib.suppress(Exception):
            cuda = ct2.get_cuda_device_count() > 0
    cuda = cuda or "CUDAExecutionProvider" in onnx_providers
    if cuda and not gpus and (smi := which("nvidia-smi")):
        out = runner([smi, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], 10)
        if out.returncode == 0:
            gpus = parse_nvidia_smi(out.stdout)
    return cuda, gpus


def detect_apple(
    torch: Any, mlx_core: Any, runner: Runner
) -> tuple[list[Accelerator], list[GpuInfo]]:
    accelerators: list[Accelerator] = []
    gpus: list[GpuInfo] = []
    with contextlib.suppress(Exception):
        if mlx_core is not None and mlx_core.metal.is_available():
            accelerators.append(Accelerator.MLX)
    with contextlib.suppress(Exception):
        if torch is not None and torch.backends.mps.is_available():
            accelerators.append(Accelerator.MPS)
            brand = runner(["sysctl", "-n", "machdep.cpu.brand_string"], 5)
            gpus.append(
                GpuInfo(
                    name=brand.stdout.strip() or "Apple GPU", vram_mb=None, backend=Accelerator.MPS
                )
            )
    return accelerators, gpus


def probe_hardware(
    runner: Runner = default_runner,
    loader: ModuleLoader = default_loader,
    which: _Which = shutil.which,
    *,
    system: str | None = None,
    machine: str | None = None,
    trial_encode: bool = True,
) -> HardwareProfile:
    system = system or platform.system()
    machine = machine or platform.machine()

    torch = loader("torch")
    onnx = loader("onnxruntime")
    onnx_providers = list(onnx.get_available_providers()) if onnx else []

    cuda, gpus = detect_cuda(torch, loader("ctranslate2"), onnx_providers, runner, which)
    accelerators = [Accelerator.CUDA] if cuda else []
    if system == "Darwin" and machine == "arm64":
        apple_acc, apple_gpus = detect_apple(torch, loader("mlx.core"), runner)
        accelerators += apple_acc
        gpus += apple_gpus
    accelerators.append(Accelerator.CPU)

    return HardwareProfile(
        system=system,
        machine=machine,
        cpu_count=os.cpu_count() or 1,
        ram_gb=total_ram_gb(),
        gpus=gpus,
        accelerators=accelerators,
        onnx_providers=onnx_providers,
        torch_version=getattr(torch, "__version__", None) if torch else None,
        ffmpeg=probe_ffmpeg(runner, which, trial_encode=trial_encode),
    )
