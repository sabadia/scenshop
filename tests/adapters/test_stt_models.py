"""Real-model checks (opt in: SCENSHOP_MODEL_TESTS=1). Speech is synthesized locally with the
macOS ``say`` command, so no audio or explicit media is stored in the repository.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from scenshop.adapters.stt.faster_whisper import FasterWhisperStt
from scenshop.config.settings import Settings
from scenshop.domain.hardware import Accelerator, FfmpegCapabilities, HardwareProfile

pytestmark = [
    pytest.mark.models,
    pytest.mark.skipif(os.environ.get("SCENSHOP_MODEL_TESTS") != "1", reason="opt-in model tests"),
    pytest.mark.skipif(shutil.which("say") is None, reason="needs macOS say"),
]

SAMPLES = {
    "en": ("Samantha", "Hello everyone. Today we are going to talk about how dubbing works."),
    "de": (
        "Anna",
        "Hallo zusammen. Heute sprechen wir darüber, wie das Synchronisieren funktioniert.",
    ),
}
HW = HardwareProfile(
    system="Darwin", machine="arm64", cpu_count=8, accelerators=[Accelerator.CPU],
    ffmpeg=FfmpegCapabilities(path="ffmpeg", ffprobe_path="ffprobe"),
)  # fmt: skip


@pytest.fixture(scope="module")
def speech(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("speech")
    out: dict[str, Path] = {}
    for lang, (voice, text) in SAMPLES.items():
        aiff, wav = root / f"{lang}.aiff", root / f"{lang}.wav"
        subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(aiff), "-ar", "16000", "-ac", "1", str(wav)],
            check=True,
        )
        out[lang] = wav
    return out


@pytest.mark.parametrize("lang", ["en", "de"])
def test_faster_whisper_tiny_detects_and_transcribes(
    speech: dict[str, Path], lang: str, tmp_path: Path
) -> None:
    settings = Settings(data_dir=tmp_path / "d", stt_model="tiny")
    stt = FasterWhisperStt(settings=settings, hardware=HW)
    detection = stt.detect_language(speech[lang])
    assert detection.language == lang
    assert detection.confidence > 0.8
    transcript = stt.transcribe(speech[lang], detection.language, lambda *_: None)
    assert transcript.segments
    assert transcript.segments[0].words
    assert all(s.end >= s.start for s in transcript.segments)


@pytest.mark.parametrize("lang", ["en", "de"])
def test_mlx_whisper_tiny_detects_and_transcribes(
    speech: dict[str, Path], lang: str, tmp_path: Path
) -> None:
    pytest.importorskip("mlx_whisper")
    from scenshop.adapters.stt.mlx_whisper import MlxWhisperStt

    settings = Settings(data_dir=tmp_path / "d", stt_model="mlx-community/whisper-tiny-mlx")
    stt = MlxWhisperStt(settings=settings, hardware=HW)
    detection = stt.detect_language(speech[lang])
    assert detection.language == lang
    transcript = stt.transcribe(speech[lang], detection.language, lambda *_: None)
    assert transcript.segments
    assert transcript.segments[0].words
