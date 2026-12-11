from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from scenshop.domain.hardware import Accelerator
from scenshop.hardware import probe
from scenshop.hardware.probe import RunResult

FIX = Path(__file__).parent.parent / "fixtures" / "ffmpeg"

LINUX_HWACCELS = "Hardware acceleration methods:\ncuda\nvaapi\nvdpau\nqsv\ndrm\nopencl\nvulkan\n"
LINUX_ENCODERS = """Encoders:
 V..... = Video
 ------
 V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC (codec h264)
 V....D h264_nvenc           NVIDIA NVENC H.264 encoder (codec h264)
 V....D hevc_nvenc           NVIDIA NVENC hevc encoder (codec hevc)
 V....D h264_vaapi           H.264/AVC (VAAPI) (codec h264)
 V....D h264_qsv             H.264 / AVC (Intel Quick Sync Video acceleration) (codec h264)
 A....D aac                  AAC (Advanced Audio Coding)
"""
LINUX_FILTERS = """Filters:
  T.. = Timeline support
 ------
 ... loudnorm          A->A       EBU R128 loudness normalization
 ... rubberband        A->A       Apply time-stretching and pitch-shifting.
 ... scale             V->V       Scale the input video size and/or convert the image format.
"""
NVSMI = "NVIDIA GeForce RTX 4090, 24564\nNVIDIA A10, 23028\n"


def test_parse_macos_recorded_output() -> None:
    version = (FIX / "macos_version.txt").read_text()
    assert probe.parse_version(version) == "9.1"
    assert probe.parse_hwaccels((FIX / "macos_hwaccels.txt").read_text()) == [
        "videotoolbox",
        "vulkan",
    ]
    encoders = probe.parse_video_encoders((FIX / "macos_encoders.txt").read_text())
    assert "h264_videotoolbox" in encoders
    assert "aac" not in encoders  # audio encoders are not video encoders
    assert set(probe.hardware_encoders(encoders)) == {
        "h264_videotoolbox",
        "hevc_videotoolbox",
        "prores_videotoolbox",
    }


def test_parse_linux_nvidia_output() -> None:
    assert probe.parse_hwaccels(LINUX_HWACCELS)[:2] == ["cuda", "vaapi"]
    encoders = probe.parse_video_encoders(LINUX_ENCODERS)
    assert probe.hardware_encoders(encoders) == [
        "h264_nvenc", "hevc_nvenc", "h264_vaapi", "h264_qsv",
    ]  # fmt: skip
    assert "libx264" in encoders
    assert probe.parse_filters(LINUX_FILTERS) >= {"loudnorm", "rubberband", "scale"}


def test_parse_version_variants() -> None:
    assert probe.parse_version("ffmpeg version 6.1.1-3ubuntu5 Copyright") == "6.1.1-3ubuntu5"
    assert probe.parse_version("ffmpeg version N-117000-gabcdef Copyright") == "N-117000-gabcdef"
    assert probe.parse_version("garbage") is None


def test_parse_hwaccels_missing_header() -> None:
    assert probe.parse_hwaccels("") == []


def test_parse_nvidia_smi() -> None:
    gpus = probe.parse_nvidia_smi(NVSMI)
    assert [g.name for g in gpus] == ["NVIDIA GeForce RTX 4090", "NVIDIA A10"]
    assert gpus[0].vram_mb == 24564
    assert all(g.backend == Accelerator.CUDA for g in gpus)
    assert probe.parse_nvidia_smi("") == []


def _fake_runner(outputs: dict[str, str], failing_encoders: frozenset[str] = frozenset()) -> Any:
    def run(args: Sequence[str], timeout: float) -> RunResult:
        joined = " ".join(args)
        if "-c:v" in args:
            encoder = args[args.index("-c:v") + 1]
            return RunResult(1 if encoder in failing_encoders else 0)
        for key, out in outputs.items():
            if key in joined:
                return RunResult(0, out)
        return RunResult(0, "")

    return run


def _which(found: set[str]) -> Any:
    return lambda name: f"/usr/bin/{name}" if name in found else None


def test_probe_ffmpeg_trial_encode_filters_broken_encoders() -> None:
    runner = _fake_runner(
        {
            "-version": "ffmpeg version 6.1 Copyright",
            "-hwaccels": LINUX_HWACCELS,
            "-encoders": LINUX_ENCODERS,
            "-filters": LINUX_FILTERS,
        },
        failing_encoders=frozenset({"h264_qsv", "h264_vaapi"}),
    )
    caps = probe.probe_ffmpeg(runner, _which({"ffmpeg", "ffprobe"}))
    assert caps.available
    assert caps.version == "6.1"
    assert caps.video_encoders == ["h264_nvenc", "hevc_nvenc"]
    assert caps.has_rubberband_filter
    assert caps.has_loudnorm_filter


def test_probe_ffmpeg_without_trial_lists_no_hw_encoders() -> None:
    runner = _fake_runner({"-encoders": LINUX_ENCODERS})
    caps = probe.probe_ffmpeg(runner, _which({"ffmpeg", "ffprobe"}), trial_encode=False)
    assert caps.video_encoders == []


def test_probe_ffmpeg_missing_binary() -> None:
    caps = probe.probe_ffmpeg(_fake_runner({}), _which(set()))
    assert not caps.available
    assert caps.path is None


def test_trial_args_per_backend() -> None:
    assert "-vaapi_device" in probe._trial_args("h264_vaapi")
    assert "-init_hw_device" in probe._trial_args("h264_qsv")
    plain = probe._trial_args("h264_nvenc")
    assert plain[plain.index("-c:v") + 1] == "h264_nvenc"
    assert plain[-2:] == ["null", "-"]


def _loader(**modules: Any) -> Any:
    return lambda name: modules.get(name)


def _torch(cuda: bool = False, mps: bool = False) -> SimpleNamespace:
    props = SimpleNamespace(name="RTX 4090", total_memory=24 * 1024**3)
    return SimpleNamespace(
        __version__="2.15.0",
        cuda=SimpleNamespace(
            is_available=lambda: cuda,
            device_count=lambda: 1,
            get_device_properties=lambda i: props,
        ),
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: mps)),
    )


def test_profile_cuda_from_torch() -> None:
    p = probe.probe_hardware(
        _fake_runner({}), _loader(torch=_torch(cuda=True)), _which(set()),
        system="Linux", machine="x86_64", trial_encode=False,
    )  # fmt: skip
    assert p.accelerators == [Accelerator.CUDA, Accelerator.CPU]
    assert p.preferred_accelerator == Accelerator.CUDA
    assert p.gpus[0].vram_mb == 24576
    assert p.torch_version == "2.15.0"


def test_profile_cuda_from_ctranslate2_uses_nvidia_smi() -> None:
    ct2 = SimpleNamespace(get_cuda_device_count=lambda: 1)
    runner = _fake_runner({"--query-gpu": NVSMI})
    p = probe.probe_hardware(
        runner, _loader(ctranslate2=ct2), _which({"nvidia-smi"}),
        system="Linux", machine="x86_64", trial_encode=False,
    )  # fmt: skip
    assert p.accelerators[0] == Accelerator.CUDA
    assert p.gpus[0].name == "NVIDIA GeForce RTX 4090"


def test_profile_cuda_from_onnx_provider() -> None:
    onnx = SimpleNamespace(
        get_available_providers=lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"]
    )
    p = probe.probe_hardware(
        _fake_runner({}), _loader(onnxruntime=onnx), _which(set()),
        system="Linux", machine="x86_64", trial_encode=False,
    )  # fmt: skip
    assert Accelerator.CUDA in p.accelerators
    assert p.onnx_providers == ["CUDAExecutionProvider", "CPUExecutionProvider"]


def test_profile_apple_silicon_mlx_and_mps() -> None:
    mlx = SimpleNamespace(metal=SimpleNamespace(is_available=lambda: True))
    runner = _fake_runner({"machdep": "Apple M2 Pro\n"})
    p = probe.probe_hardware(
        runner, _loader(torch=_torch(mps=True), **{"mlx.core": mlx}), _which(set()),
        system="Darwin", machine="arm64", trial_encode=False,
    )  # fmt: skip
    assert p.accelerators == [Accelerator.MLX, Accelerator.MPS, Accelerator.CPU]
    assert p.preferred_accelerator == Accelerator.MLX
    assert p.gpus[0].name == "Apple M2 Pro"


def test_profile_intel_mac_never_reports_apple_accelerators() -> None:
    mlx = SimpleNamespace(metal=SimpleNamespace(is_available=lambda: True))
    p = probe.probe_hardware(
        _fake_runner({}), _loader(**{"mlx.core": mlx}), _which(set()),
        system="Darwin", machine="x86_64", trial_encode=False,
    )  # fmt: skip
    assert p.accelerators == [Accelerator.CPU]


def test_broken_torch_does_not_break_probe() -> None:
    broken = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    )
    p = probe.probe_hardware(
        _fake_runner({}), _loader(torch=broken), _which(set()),
        system="Linux", machine="x86_64", trial_encode=False,
    )  # fmt: skip
    assert p.accelerators == [Accelerator.CPU]


def test_default_loader_missing_module() -> None:
    assert probe.default_loader("definitely_not_installed_module_xyz") is None


def test_default_runner_handles_missing_binary() -> None:
    result = probe.default_runner(["/no/such/binary-xyz"], 2)
    assert result.returncode == 127


def test_total_ram_is_positive_or_none() -> None:
    ram = probe.total_ram_gb()
    assert ram is None or ram > 0
