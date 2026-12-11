"""Real-ffmpeg tests for the dub mix. Signals are synthetic sines, so every claim is measurable:
dub = 440 Hz, background = 220 Hz, original vocals = 880 Hz."""

import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from scenshop.adapters.media import mixing
from scenshop.adapters.media.ffmpeg import FfmpegToolkit
from scenshop.domain.audio import TimelineClip

needs_ffmpeg = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg not installed"
)
DUB_HZ, BG_HZ, VOC_HZ = 440.0, 220.0, 880.0


# ---- pure graph helpers ---------------------------------------------------------------------


def test_merge_windows_sorts_merges_and_drops_empty() -> None:
    merged = mixing.merge_windows([(5.0, 6.0), (1.0, 2.0), (2.02, 3.0), (7.0, 7.0), (-1.0, 0.5)])
    assert merged == [(0.0, 0.5), (1.0, 3.0), (5.0, 6.0)]


def test_gate_expression_covers_every_window() -> None:
    assert mixing.gate_expression([(1.0, 2.0), (3.5, 4.0)]) == (
        "between(t,1.000,2.000)+between(t,3.500,4.000)"
    )


def test_batches_split_large_clip_lists() -> None:
    clips = [TimelineClip(path=Path("x.wav"), start_s=float(i)) for i in range(100)]
    assert [len(b) for b in mixing.batches(clips)] == [48, 48, 4]


def test_bus_graph_delays_in_milliseconds_and_never_normalises() -> None:
    graph = mixing.bus_graph([TimelineClip(path=Path("a.wav"), start_s=1.2345, gain_db=-3.0)])
    assert "adelay=1234:all=1" in graph or "adelay=1235:all=1" in graph
    assert "volume=-3.00dB" in graph
    assert "normalize=0" in graph


# ---- helpers for real audio -------------------------------------------------------------------


def sine(path: Path, hz: float, seconds: float, *, amp: float = 0.5, stereo: bool = False) -> Path:
    # lavfi sine has a fixed amplitude of 1/8; stereo is built with pan so there is no -3 dB upmix
    tail = ",pan=stereo|c0=c0|c1=c0" if stereo else ""
    expr = f"sine=f={hz}:d={seconds}:r=48000,volume={amp * 8}{tail}"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", expr, "-c:a", "pcm_s16le", str(path)],
        check=True,
    )
    return path


def samples(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        rate, channels = w.getframerate(), w.getnchannels()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float64)
    mono = data.reshape(-1, channels).mean(axis=1) / 32768.0
    return mono, rate


def level(path: Path, hz: float, start: float, end: float) -> float:
    """Amplitude of ``hz`` in [start, end] seconds (single-bin DFT)."""
    data, rate = samples(path)
    seg = data[int(start * rate) : int(end * rate)]
    t = np.arange(len(seg)) / rate
    return float(
        2
        * np.hypot(
            (seg * np.cos(2 * np.pi * hz * t)).mean(), (seg * np.sin(2 * np.pi * hz * t)).mean()
        )
    )


@pytest.fixture
def toolkit() -> FfmpegToolkit:
    return FfmpegToolkit()


# ---- mix_dub ---------------------------------------------------------------------------------


@needs_ffmpeg
def test_clips_land_at_their_start_times(toolkit: FfmpegToolkit, tmp_path: Path) -> None:
    clip = sine(tmp_path / "clip.wav", DUB_HZ, 1.0)
    out = toolkit.mix_dub(
        [TimelineClip(path=clip, start_s=2.0), TimelineClip(path=clip, start_s=6.0, gain_db=-6.0)],
        10.0,
        tmp_path / "mix.wav",
        work_dir=tmp_path / "w",
    )
    assert level(out, DUB_HZ, 2.1, 2.9) == pytest.approx(0.5, abs=0.05)
    assert level(out, DUB_HZ, 6.1, 6.9) == pytest.approx(0.25, abs=0.03)  # -6 dB
    assert level(out, DUB_HZ, 0.0, 1.8) < 0.01
    assert level(out, DUB_HZ, 3.2, 5.8) < 0.01
    data, rate = samples(out)
    assert len(data) / rate == pytest.approx(10.0, abs=0.05)  # exactly the media duration


@needs_ffmpeg
def test_no_clips_yields_silence_of_the_right_length(
    toolkit: FfmpegToolkit, tmp_path: Path
) -> None:
    out = toolkit.mix_dub([], 4.0, tmp_path / "mix.wav", work_dir=tmp_path / "w")
    data, rate = samples(out)
    assert len(data) / rate == pytest.approx(4.0, abs=0.05)
    assert np.abs(data).max() < 1e-3


@needs_ffmpeg
def test_more_clips_than_one_batch(toolkit: FfmpegToolkit, tmp_path: Path) -> None:
    clip = sine(tmp_path / "blip.wav", DUB_HZ, 0.1)
    clips = [TimelineClip(path=clip, start_s=i * 0.2) for i in range(100)]  # 3 batches
    out = toolkit.mix_dub(clips, 21.0, tmp_path / "mix.wav", work_dir=tmp_path / "w")
    assert level(out, DUB_HZ, 0.02, 0.08) == pytest.approx(0.5, abs=0.06)  # first
    assert level(out, DUB_HZ, 19.82, 19.88) == pytest.approx(0.5, abs=0.06)  # 100th, last batch
    assert level(out, DUB_HZ, 20.2, 20.9) < 0.01


@needs_ffmpeg
def test_background_is_preserved_and_ducked_under_speech(
    toolkit: FfmpegToolkit, tmp_path: Path
) -> None:
    clip = sine(tmp_path / "clip.wav", DUB_HZ, 2.0)
    bg = sine(tmp_path / "bg.wav", BG_HZ, 10.0, amp=0.4, stereo=True)
    out = toolkit.mix_dub(
        [TimelineClip(path=clip, start_s=4.0)],
        10.0,
        tmp_path / "mix.wav",
        background=bg,
        dub_windows=[(4.0, 6.0)],
        work_dir=tmp_path / "w",
    )
    outside = level(out, BG_HZ, 0.5, 3.5)
    assert outside == pytest.approx(0.4, abs=0.04)  # untouched away from speech
    assert level(out, BG_HZ, 4.8, 5.8) < outside * 0.8  # ducked while the dub speaks
    assert level(out, DUB_HZ, 4.5, 5.5) > 0.3  # and the dub stays on top
    unducked = toolkit.mix_dub(
        [TimelineClip(path=clip, start_s=4.0)], 10.0, tmp_path / "flat.wav",
        background=bg, duck_background=False, work_dir=tmp_path / "w2",
    )  # fmt: skip
    assert level(unducked, BG_HZ, 4.8, 5.8) == pytest.approx(0.4, abs=0.04)


@needs_ffmpeg
def test_original_vocals_survive_outside_dub_windows_and_bleed_inside(
    toolkit: FfmpegToolkit, tmp_path: Path
) -> None:
    clip = sine(tmp_path / "clip.wav", DUB_HZ, 2.0)
    vocals = sine(tmp_path / "vocals.wav", VOC_HZ, 10.0, amp=0.5, stereo=True)
    windows = [(4.0, 6.0)]
    out = toolkit.mix_dub(
        [TimelineClip(path=clip, start_s=4.0)], 10.0, tmp_path / "a.wav",
        original_bleed_db=-18.0, work_dir=tmp_path / "w",
        dub_windows=windows, original_vocals=vocals,
    )  # fmt: skip
    assert level(out, VOC_HZ, 0.5, 3.5) == pytest.approx(0.5, abs=0.05)  # laughs/breaths kept
    assert level(out, VOC_HZ, 6.5, 9.5) == pytest.approx(0.5, abs=0.05)
    assert level(out, VOC_HZ, 4.3, 5.7) == pytest.approx(0.5 * 10 ** (-18 / 20), abs=0.02)
    muted = toolkit.mix_dub(
        [TimelineClip(path=clip, start_s=4.0)], 10.0, tmp_path / "b.wav",
        original_bleed_db=-80.0, work_dir=tmp_path / "w2",
        dub_windows=windows, original_vocals=vocals,
    )  # fmt: skip
    assert level(muted, VOC_HZ, 4.3, 5.7) < 0.005


# ---- encode + loudness -----------------------------------------------------------------------


@needs_ffmpeg
@pytest.mark.parametrize(
    ("name", "codec"), [("a.m4a", "aac"), ("a.mp3", "mp3"), ("a.wav", "pcm_s16le")]
)
def test_encode_audio_picks_the_codec_from_the_extension(
    toolkit: FfmpegToolkit, tmp_path: Path, name: str, codec: str
) -> None:
    src = sine(tmp_path / "src.wav", DUB_HZ, 1.0)
    out = toolkit.encode_audio(src, tmp_path / name)
    info = toolkit.probe(out)
    assert info.audio_streams[0].codec == codec
    assert info.duration_s == pytest.approx(1.0, abs=0.15)


@needs_ffmpeg
def test_mixed_dub_normalises_to_the_loudness_target(
    toolkit: FfmpegToolkit, tmp_path: Path
) -> None:
    clip = sine(tmp_path / "clip.wav", DUB_HZ, 8.0, amp=0.05)  # quiet source
    raw = toolkit.mix_dub(
        [TimelineClip(path=clip, start_s=0.5)], 10.0, tmp_path / "raw.wav", work_dir=tmp_path / "w"
    )
    first = toolkit.loudnorm(raw, tmp_path / "norm.wav", target_lufs=-16.0)
    assert first.input_lufs < -25  # was quiet
    again = toolkit.loudnorm(tmp_path / "norm.wav", tmp_path / "norm2.wav", target_lufs=-16.0)
    assert again.input_lufs == pytest.approx(-16.0, abs=1.0)
