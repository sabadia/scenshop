"""Real BS-Roformer separation on a synthetic speech + music mixture (opt in).

    SCENSHOP_MODEL_TESTS=1 uv run --extra separation --extra local-stt \
        pytest tests/adapters/test_separate_model.py

Downloads the separation weights on first run. Speech comes from macOS ``say``; the "music" is
synthetic chords, so nothing is stored in the repository.
"""

import os
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from scenshop.adapters.media.ffmpeg import FfmpegToolkit
from scenshop.adapters.separate.audio_separator import AudioSeparatorSeparator
from scenshop.adapters.stt.faster_whisper import FasterWhisperStt
from scenshop.config.settings import Settings
from scenshop.domain.hardware import Accelerator, FfmpegCapabilities, HardwareProfile

pytestmark = [
    pytest.mark.models,
    pytest.mark.skipif(os.environ.get("SCENSHOP_MODEL_TESTS") != "1", reason="opt-in model tests"),
    pytest.mark.skipif(shutil.which("say") is None, reason="needs macOS say"),
]
HW = HardwareProfile(
    system="X", machine="y", cpu_count=8, accelerators=[Accelerator.CPU],
    ffmpeg=FfmpegCapabilities(path="ffmpeg", ffprobe_path="ffprobe"),
)  # fmt: skip
CHORD = (220.0, 277.18, 329.63)
TEXT = "Hello everyone. Today we are going to talk about how dubbing works."


def run(*args: str) -> None:
    subprocess.run(args, check=True, capture_output=True)


def tonal_energy(path: Path) -> float:
    """Energy at the chord frequencies, relative to total energy."""
    with wave.open(str(path)) as w:
        rate, ch = w.getframerate(), w.getnchannels()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(float) / 32768
    mono = data.reshape(-1, ch).mean(axis=1)
    spectrum = np.abs(np.fft.rfft(mono * np.hanning(len(mono)))) ** 2
    freqs = np.fft.rfftfreq(len(mono), 1 / rate)
    tonal = sum(spectrum[np.abs(freqs - f) < 3.0].sum() for f in CHORD)
    return float(tonal / max(spectrum.sum(), 1e-12))


@pytest.fixture(scope="module")
def mixture(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("mix")
    run("say", "-v", "Samantha", "-o", str(root / "speech.aiff"), TEXT)
    chords = "+".join(f"sin(2*PI*{f}*t)" for f in CHORD)
    run(
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi",
        "-i", f"aevalsrc='0.08*({chords})':d=12:s=44100", str(root / "music.wav"),
    )  # fmt: skip
    run(
        "ffmpeg", "-v", "error", "-y",
        "-i", str(root / "speech.aiff"), "-i", str(root / "music.wav"),
        "-filter_complex", "[0:a]aresample=44100,pan=stereo|c0=c0|c1=c0,adelay=1000:all=1[s];"
        "[1:a]pan=stereo|c0=c0|c1=c0[m];[s][m]amix=inputs=2:normalize=0:duration=longest",
        "-ar", "44100", str(root / "mix.wav"),
    )  # fmt: skip
    return root / "mix.wav"


def test_speech_goes_to_vocals_and_music_to_background(
    mixture: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    cache = Path(os.environ.get("SCENSHOP_SEPARATION_CACHE", "")) or tmp_path_factory.mktemp(
        "cache"
    )
    settings = Settings(data_dir=cache)
    out = tmp_path_factory.mktemp("stems")
    result = AudioSeparatorSeparator(settings=settings, hardware=HW).separate(
        mixture, out, lambda *_: None
    )
    assert result.vocals.is_file()
    assert result.background.is_file()
    # the music lives in the background stem, not in the vocals
    assert tonal_energy(result.background) > 3 * tonal_energy(result.vocals)
    # the speech lives in the vocals stem: Whisper can read it back after the stage's resample
    audio = FfmpegToolkit().extract_audio(result.vocals, out / "vocals16k.wav")
    stt = FasterWhisperStt(settings=Settings(data_dir=out / "w", stt_model="tiny"), hardware=HW)
    vocals_text = " ".join(
        s.text for s in stt.transcribe(audio, "en", lambda *_: None).segments
    ).lower()
    assert "dubbing" in vocals_text, vocals_text
    bg16 = FfmpegToolkit().extract_audio(result.background, out / "bg16k.wav")
    background_text = " ".join(
        s.text for s in stt.transcribe(bg16, "en", lambda *_: None).segments
    ).lower()
    assert "dubbing" not in background_text, background_text  # no speech leaked into the music
