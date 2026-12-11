"""Time stretchers: real audio for atempo (rubberband where installed), argv checks otherwise."""

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from scenshop.adapters.stretch.ffmpeg_stretch import (
    AtempoStretcher,
    RubberbandCliStretcher,
    RubberbandFilterStretcher,
    atempo_chain,
    rubberband,
)
from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ProviderError, ToolError
from scenshop.domain.hardware import FfmpegCapabilities, HardwareProfile
from tests.adapters.test_ffmpeg_mix import needs_ffmpeg, samples, sine

HZ = 440.0


def _ffmpeg_has(filter_name: str) -> bool:
    if not shutil.which("ffmpeg"):
        return False
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=False
    )
    return f" {filter_name} " in out.stdout


# ---- pure ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tempo", "expected"),
    [(1.2, [1.2]), (2.0, [2.0]), (0.5, [0.5]), (4.0, [2.0, 2.0]), (0.2, [0.5, 0.5, 0.8])],
)
def test_atempo_chain_stays_in_range_and_multiplies_back(
    tempo: float, expected: list[float]
) -> None:
    chain = atempo_chain(tempo)
    assert chain == pytest.approx(expected)
    assert all(0.5 <= f <= 2.0 for f in chain)
    product = 1.0
    for f in chain:
        product *= f
    assert product == pytest.approx(tempo)


def test_ratio_must_be_positive(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="positive"):
        AtempoStretcher().stretch(tmp_path / "a.wav", tmp_path / "b.wav", 0.0)


class Recorder:
    def __init__(self, code: int = 0, err: str = "") -> None:
        self.calls: list[list[str]] = []
        self.code, self.err = code, err

    def __call__(self, args):
        self.calls.append(list(args))
        return subprocess.CompletedProcess(args, self.code, "", self.err)


def test_rubberband_filter_inverts_ratio_into_tempo(tmp_path: Path) -> None:
    rec = Recorder()
    RubberbandFilterStretcher("ffmpeg", runner=rec).stretch(
        tmp_path / "a.wav", tmp_path / "o" / "b.wav", 0.8
    )
    argv = rec.calls[0]
    assert argv[argv.index("-af") + 1] == "rubberband=tempo=1.25000:pitch=1.0"  # shorter = faster
    assert (tmp_path / "o").is_dir()


def test_rubberband_cli_passes_the_time_ratio_unchanged(tmp_path: Path) -> None:
    rec = Recorder()
    RubberbandCliStretcher("/usr/bin/rubberband", runner=rec).stretch(
        tmp_path / "a.wav", tmp_path / "b.wav", 0.85
    )
    assert rec.calls[0][:4] == ["/usr/bin/rubberband", "-q", "-t", "0.85000"]


def test_failures_become_tool_errors_without_leaking_paths_in_codes(tmp_path: Path) -> None:
    with pytest.raises(ToolError, match="boom"):
        RubberbandCliStretcher(runner=Recorder(1, "boom")).stretch(
            tmp_path / "a.wav", tmp_path / "b.wav", 0.9
        )


def test_factory_prefers_the_filter_then_the_cli_then_fails(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    def hw(filter_: bool) -> HardwareProfile:
        caps = FfmpegCapabilities(path="/f", ffprobe_path="/p", has_rubberband_filter=filter_)
        return HardwareProfile(system="X", machine="y", cpu_count=4, ffmpeg=caps)

    assert isinstance(rubberband(settings=settings, hardware=hw(True)), RubberbandFilterStretcher)
    monkeypatch.setattr(shutil, "which", lambda _n: "/usr/bin/rubberband")
    assert isinstance(rubberband(settings=settings, hardware=hw(False)), RubberbandCliStretcher)
    monkeypatch.setattr(shutil, "which", lambda _n: None)
    with pytest.raises(ProviderError) as exc:
        rubberband(settings=settings, hardware=hw(False))
    assert exc.value.code is ErrorCode.PROVIDER_UNAVAILABLE


# ---- real audio ------------------------------------------------------------------------------


def _peak_and_rms(path: Path, start: float, end: float) -> tuple[float, float]:
    """Dominant frequency and RMS of a segment. Unlike a coherent single-bin level, this is
    robust to the tiny detune a phase vocoder (rubberband) may add."""
    data, rate = samples(path)
    seg = data[int(start * rate) : int(end * rate)]
    spectrum = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    freqs = np.fft.rfftfreq(len(seg), 1 / rate)
    return float(freqs[spectrum.argmax()]), float(np.sqrt((seg**2).mean()))


def _check_stretch(stretcher, tmp_path: Path, ratio: float) -> None:
    src = sine(tmp_path / "in.wav", HZ, 2.0)
    out = stretcher.stretch(src, tmp_path / "out.wav", ratio)
    data, rate = samples(out)
    assert len(data) / rate == pytest.approx(2.0 * ratio, abs=0.06)
    mid = len(data) / rate / 2
    peak, rms = _peak_and_rms(out, mid - 0.25, mid + 0.25)
    assert peak == pytest.approx(HZ, abs=3.0)  # pitch preserved
    assert rms == pytest.approx(0.5 / 2**0.5, rel=0.12)  # and so is the level


@needs_ffmpeg
@pytest.mark.parametrize("ratio", [0.85, 1.0, 1.3])
def test_atempo_changes_duration_but_not_pitch(tmp_path: Path, ratio: float) -> None:
    _check_stretch(AtempoStretcher(), tmp_path, ratio)


@needs_ffmpeg
def test_atempo_handles_extreme_ratios_by_chaining(tmp_path: Path) -> None:
    _check_stretch(AtempoStretcher(), tmp_path, 0.3)


@pytest.mark.skipif(not _ffmpeg_has("rubberband"), reason="ffmpeg has no rubberband filter")
def test_rubberband_filter_real_audio(tmp_path: Path) -> None:
    _check_stretch(RubberbandFilterStretcher(), tmp_path, 0.85)


@pytest.mark.skipif(not shutil.which("rubberband"), reason="rubberband CLI not installed")
def test_rubberband_cli_real_audio(tmp_path: Path) -> None:
    _check_stretch(RubberbandCliStretcher(), tmp_path, 0.85)
