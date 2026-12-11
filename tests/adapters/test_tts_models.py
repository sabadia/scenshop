"""Real Kokoro model, verified by transcribing its output with real Whisper (opt in).

    SCENSHOP_MODEL_TESTS=1 SCENSHOP_KOKORO_MODEL_DIR=/dir/with/kokoro-files \\
        uv run --extra local-tts --extra local-stt pytest tests/adapters/test_tts_models.py

The directory must already hold ``kokoro-v1.0.onnx`` and ``voices-v1.0.bin`` (no 350 MB download
happens implicitly). The files are synthetic speech; nothing is stored in the repository.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from scenshop.adapters.stt.faster_whisper import FasterWhisperStt
from scenshop.adapters.tts.kokoro import KokoroSynthesizer
from scenshop.config.settings import Settings
from scenshop.domain.hardware import Accelerator, FfmpegCapabilities, HardwareProfile

MODEL_DIR = os.environ.get("SCENSHOP_KOKORO_MODEL_DIR")
pytestmark = [
    pytest.mark.models,
    pytest.mark.skipif(os.environ.get("SCENSHOP_MODEL_TESTS") != "1", reason="opt-in model tests"),
    pytest.mark.skipif(not MODEL_DIR, reason="set SCENSHOP_KOKORO_MODEL_DIR"),
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed"),
]
HW = HardwareProfile(
    system="X", machine="y", cpu_count=8, accelerators=[Accelerator.CPU],
    ffmpeg=FfmpegCapabilities(path="ffmpeg", ffprobe_path="ffprobe"),
)  # fmt: skip


@pytest.fixture(scope="module")
def synth(tmp_path_factory: pytest.TempPathFactory) -> KokoroSynthesizer:
    settings = Settings(
        data_dir=tmp_path_factory.mktemp("d"), kokoro_model_dir=Path(MODEL_DIR or "")
    )
    return KokoroSynthesizer(settings=settings, hardware=HW)


def to_16k(src: Path, dst: Path) -> Path:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-ar", "16000", "-ac", "1", str(dst)],
        check=True,
    )
    return dst


@pytest.mark.parametrize(
    ("lang", "text", "keyword"),
    [
        ("en", "Hello everyone. Today we are going to talk about how dubbing works.", "dubbing"),
        ("es", "Hola a todos. Hoy vamos a hablar sobre cómo funciona el doblaje.", "doblaje"),
        (
            "fr",
            "Bonjour à tous. Aujourd'hui nous allons parler du doublage.",
            "aujourd",
        ),  # tiny whisper mishears doublage,
    ],
)
def test_kokoro_speech_is_intelligible_and_in_the_right_language(
    synth: KokoroSynthesizer, tmp_path: Path, lang: str, text: str, keyword: str
) -> None:
    voices = synth.voices(lang)
    assert voices  # some languages have a single voice (French: ff_siwis)
    clip = synth.synthesize(
        text, voice=voices[0].id, language=lang, out_path=tmp_path / "o.wav", unit_id=1
    )
    assert 2.0 < clip.duration_s < 12.0
    stt = FasterWhisperStt(
        settings=Settings(data_dir=tmp_path / "s", stt_model="tiny"), hardware=HW
    )
    audio = to_16k(clip.path, tmp_path / "o16.wav")
    assert stt.detect_language(audio).language == lang
    transcript = stt.transcribe(audio, lang, lambda *_: None)
    heard = " ".join(s.text for s in transcript.segments).lower()
    assert keyword in heard, heard
