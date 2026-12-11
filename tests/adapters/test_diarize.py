"""pyannote adapter with fake ``pyannote.audio`` and ``torch`` modules (gated weights, no token)."""

import sys
import types
import wave
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
import pytest
from pydantic import SecretStr

from scenshop.adapters.diarize.pyannote import MODEL, PyannoteDiarizer, turns_from
from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import Accelerator, FfmpegCapabilities, HardwareProfile
from scenshop.domain.transcript import Segment, Transcript, Word

SECRET = "tok-secret-value"


def profile(*accel: Accelerator) -> HardwareProfile:
    return HardwareProfile(
        system="X", machine="y", cpu_count=4, accelerators=[*accel, Accelerator.CPU],
        ffmpeg=FfmpegCapabilities(path="f", ffprobe_path="p"),
    )  # fmt: skip


class FakeSegment:
    def __init__(self, start: float, end: float) -> None:
        self.start, self.end = start, end


class FakeAnnotation:
    def __init__(self, rows: list[tuple[float, float, str]]) -> None:
        self.rows = rows

    def itertracks(self, yield_label: bool = False):
        assert yield_label
        for i, (s, e, label) in enumerate(self.rows):
            yield FakeSegment(s, e), i, label


class FakeOutput:
    def __init__(self, rows: list[tuple[float, float, str]], exclusive: bool = True) -> None:
        self.speaker_diarization = FakeAnnotation([(0.0, 99.0, "WRONG")])
        if exclusive:
            self.exclusive_speaker_diarization = FakeAnnotation(rows)
        else:
            self.speaker_diarization = FakeAnnotation(rows)


class FakePipeline:
    instances: ClassVar[list["FakePipeline"]] = []
    rows: ClassVar[list[tuple[float, float, str]]] = [(0.0, 1.0, "A"), (1.0, 3.0, "B")]
    exclusive = True
    fail = False

    def __init__(self) -> None:
        self.device: Any = None
        self.calls: list[tuple[Any, Any]] = []

    @classmethod
    def from_pretrained(cls, name: str, token: str) -> "FakePipeline | None":
        cls.last_args = (name, token)  # type: ignore[attr-defined]
        if name == "denied":
            return None
        if name == "boom":
            raise OSError(f"401 for token {token}")
        pipe = cls()
        cls.instances.append(pipe)
        return pipe

    def to(self, device: Any) -> None:
        self.device = device

    def __call__(self, inputs: dict[str, Any], hook: Any) -> FakeOutput:
        if self.fail:
            raise RuntimeError(f"bad audio {SECRET}")
        self.calls.append((inputs, hook))
        hook("segmentation", None, None, total=2, completed=1)
        return FakeOutput(self.rows, self.exclusive)


class FakeTensor:
    def __init__(self, array: np.ndarray) -> None:
        self.array = array
        self.shape = array.shape

    def unsqueeze(self, dim: int) -> "FakeTensor":
        return FakeTensor(np.expand_dims(self.array, dim))


@pytest.fixture(autouse=True)
def fake_libs(monkeypatch: pytest.MonkeyPatch) -> None:
    FakePipeline.instances = []
    FakePipeline.rows = [(0.0, 1.0, "A"), (1.0, 3.0, "B")]
    FakePipeline.exclusive = True
    FakePipeline.fail = False
    torch = types.SimpleNamespace(from_numpy=FakeTensor, device=lambda name: f"dev:{name}")
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "pyannote.audio", types.SimpleNamespace(Pipeline=FakePipeline))


def wav(path: Path, seconds: float = 3.0, rate: int = 16000) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * seconds))
    return path


def settings_with_token(settings: Settings, **extra: Any) -> Settings:
    return settings.model_copy(update={"hf_token": SecretStr(SECRET), **extra})


def two_speaker_transcript() -> Transcript:
    spec = [("hi", 0.1, 0.5), ("there", 0.6, 0.9), ("hello", 1.2, 1.6), ("you", 1.7, 2.1)]
    ws = [Word(text=t, start=s, end=e) for t, s, e in spec]
    return Transcript(
        language="en",
        segments=[Segment(id=0, start=0.1, end=2.1, text="hi there hello you", words=ws)],
    )


def test_turns_are_converted_to_plain_values() -> None:
    turns = turns_from(FakeAnnotation([(0.5, 1.5, "S1")]))
    assert [(t.start, t.end, t.speaker) for t in turns] == [(0.5, 1.5, "S1")]


def test_diarizes_by_waveform_splits_segment_and_reports_progress(
    settings: Settings, tmp_path: Path
) -> None:
    log: list[tuple[float, str | None]] = []
    diarizer = PyannoteDiarizer(settings=settings_with_token(settings), hardware=profile())
    out = diarizer.diarize(
        wav(tmp_path / "v.wav"), two_speaker_transcript(), lambda f, m=None: log.append((f, m))
    )
    assert [(s.speaker, s.text) for s in out.segments] == [("A", "hi there"), ("B", "hello you")]
    pipe = FakePipeline.instances[0]
    inputs, _hook = pipe.calls[0]
    assert set(inputs) == {"waveform", "sample_rate"}  # decoded here, not by torchcodec
    assert inputs["sample_rate"] == 16000
    assert inputs["waveform"].shape == (1, 48000)
    assert FakePipeline.last_args == (MODEL, SECRET)  # type: ignore[attr-defined]
    assert (0.5, "segmentation") in log


def test_uses_the_overlap_free_annotation_when_available(
    settings: Settings, tmp_path: Path
) -> None:
    FakePipeline.exclusive = False  # older output: only speaker_diarization
    diarizer = PyannoteDiarizer(settings=settings_with_token(settings), hardware=profile())
    out = diarizer.diarize(wav(tmp_path / "v.wav"), two_speaker_transcript(), lambda *_: None)
    assert {s.speaker for s in out.segments} == {"A", "B"}


@pytest.mark.parametrize(
    ("accel", "device"),
    [(Accelerator.CUDA, "dev:cuda"), (Accelerator.MPS, "dev:mps"), (None, None)],
)
def test_pipeline_is_moved_to_the_best_accelerator(
    settings: Settings, tmp_path: Path, accel: Accelerator | None, device: str | None
) -> None:
    hw = profile(accel) if accel else profile()
    PyannoteDiarizer(settings=settings_with_token(settings), hardware=hw).diarize(
        wav(tmp_path / "v.wav"), two_speaker_transcript(), lambda *_: None
    )
    assert FakePipeline.instances[0].device == device


def test_pipeline_is_loaded_once_per_diarizer(settings: Settings, tmp_path: Path) -> None:
    diarizer = PyannoteDiarizer(settings=settings_with_token(settings), hardware=profile())
    for _ in range(2):
        diarizer.diarize(wav(tmp_path / "v.wav"), two_speaker_transcript(), lambda *_: None)
    assert len(FakePipeline.instances) == 1


def test_no_token_is_unavailable_and_never_leaks_one(settings: Settings) -> None:
    with pytest.raises(ProviderError) as exc:
        PyannoteDiarizer(settings=settings, hardware=profile())
    assert exc.value.code is ErrorCode.PROVIDER_UNAVAILABLE
    assert "HF_TOKEN" in exc.value.message


@pytest.mark.parametrize("model", ["denied", "boom"])
def test_gated_or_failing_model_loads_give_actionable_errors_without_the_token(
    settings: Settings, tmp_path: Path, model: str
) -> None:
    diarizer = PyannoteDiarizer(
        settings=settings_with_token(settings, diarization_model=model), hardware=profile()
    )
    with pytest.raises(ProviderError) as exc:
        diarizer.diarize(wav(tmp_path / "v.wav"), two_speaker_transcript(), lambda *_: None)
    assert exc.value.code is ErrorCode.PROVIDER_UNAVAILABLE
    assert "conditions" in exc.value.message
    assert SECRET not in exc.value.message


def test_runtime_failures_are_wrapped_without_the_library_message(
    settings: Settings, tmp_path: Path
) -> None:
    FakePipeline.fail = True
    diarizer = PyannoteDiarizer(settings=settings_with_token(settings), hardware=profile())
    with pytest.raises(ProviderError) as exc:
        diarizer.diarize(wav(tmp_path / "v.wav"), two_speaker_transcript(), lambda *_: None)
    assert exc.value.code is ErrorCode.PROVIDER_FAILED
    assert SECRET not in exc.value.message


def test_registered_as_an_entry_point() -> None:
    from scenshop.services.registry import load_provider

    assert callable(load_provider("pyannote"))
