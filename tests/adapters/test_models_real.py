"""Real Whisper tiny through the model manager (opt in, downloads about 75 MB).

    SCENSHOP_MODEL_TESTS=1 uv run --extra local-stt pytest tests/adapters/test_models_real.py

Guards a leak the fakes cannot show: recent huggingface_hub keeps weights in a blob store shared
by every repo, outside the model's own folder, so deleting only that folder frees almost nothing.
"""

import os
from pathlib import Path

import pytest

from scenshop.adapters.stt.faster_whisper import FasterWhisperStt
from scenshop.config.settings import Settings
from scenshop.domain.hardware import FfmpegCapabilities, HardwareProfile

pytestmark = [
    pytest.mark.models,
    pytest.mark.skipif(os.environ.get("SCENSHOP_MODEL_TESTS") != "1", reason="opt-in model tests"),
]
HW = HardwareProfile(
    system="X", machine="y", cpu_count=4, ffmpeg=FfmpegCapabilities(path="f", ffprobe_path="p")
)


def bytes_under(folder: Path) -> int:
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file() and not f.is_symlink())


def test_pull_list_and_remove_really_free_the_weights(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, stt_model="tiny")
    stt = FasterWhisperStt(settings=settings, hardware=HW)
    assert not stt.models()[0].installed
    info = stt.pull(lambda *_: None)[0]
    assert info.installed
    assert info.size_bytes > 50_000_000  # the weights, wherever the cache keeps them
    assert stt.remove() >= 50_000_000
    assert not stt.models()[0].installed
    assert bytes_under(settings.models_dir) < 1_000_000  # nothing big left behind
