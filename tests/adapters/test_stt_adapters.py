"""STT adapters against mocked backends (real-model checks live in test_stt_models.py)."""

import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import numpy as np
import pytest

from scenshop.adapters.stt.faster_whisper import FasterWhisperStt, default_model
from scenshop.adapters.stt.groq import GroqWhisperStt
from scenshop.adapters.stt.mlx_whisper import MlxWhisperStt
from scenshop.adapters.stt.whisperx import WhisperxStt
from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import Accelerator, FfmpegCapabilities, HardwareProfile
from scenshop.domain.language import language_from_name
from scenshop.services.registry import load_provider
from scenshop.speech.windows import split_wav

RATE = 16000
F = np.float64  # whisper libraries return numpy scalars


def hw(*accel: Accelerator) -> HardwareProfile:
    return HardwareProfile(
        system="X", machine="y", cpu_count=4, accelerators=[*accel, Accelerator.CPU],
        ffmpeg=FfmpegCapabilities(path="/f", ffprobe_path="/p"),
    )  # fmt: skip


def wav(path: Path, seconds: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    t = np.arange(int(seconds * RATE)) / RATE
    pcm = (0.3 * np.sin(2 * np.pi * 220 * t) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return path


def no_progress(_f: float, _m: str | None = None) -> None:
    return None


# ---- language names ----------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "code"),
    [("English", "en"), ("japanese", "ja"), ("Castilian", "es"), ("haitian creole", "ht"),
     ("zh", "zh"), ("pt-BR", "pt"), ("Mandarin", "zh")],
)  # fmt: skip
def test_language_from_name(name: str, code: str) -> None:
    assert language_from_name(name) == code


def test_language_from_name_unknown() -> None:
    assert language_from_name("klingon!") is None


# ---- faster-whisper ----------------------------------------------------------


class FakeFwModel:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def detect_language(
        self, audio: Any = None, **_: Any
    ) -> tuple[str, float, list[tuple[str, float]]]:
        assert audio is not None
        assert len(audio) <= 30 * RATE
        return "ja", 0.9, [("ko", 0.07), ("ja", 0.9), ("zh", 0.01), ("en", 0.005), ("de", 0.001)]

    def transcribe(self, audio: Any, **kw: Any) -> tuple[Any, Any]:
        self.calls.append({"samples": len(audio), **kw})
        word = SimpleNamespace(word=" hello", start=0.1, end=0.5, probability=0.93)
        junk = SimpleNamespace(word="  ", start=0.5, end=0.5, probability=1.4)
        segs = [
            SimpleNamespace(
                start=0.1, end=2.0, text=" hello there ", words=[word, junk],
                avg_logprob=-0.25, no_speech_prob=0.02, compression_ratio=1.1,
            ),
            SimpleNamespace(
                start=2.5, end=4.0, text="more", words=None,
                avg_logprob=-0.4, no_speech_prob=0.1, compression_ratio=1.3,
            ),
        ]  # fmt: skip
        return iter(segs), SimpleNamespace(language="ja", duration=4.0)


def test_faster_whisper_model_choice_by_hardware(settings: Settings) -> None:
    assert default_model(hw()) == "small"
    assert default_model(hw(Accelerator.CUDA)) == "large-v3-turbo"
    seen: list[tuple[str, ...]] = []

    def loader(*args: str) -> FakeFwModel:
        seen.append(args)
        return FakeFwModel()

    FasterWhisperStt(
        settings=settings, hardware=hw(Accelerator.CUDA), loader=loader
    ).detect_language(wav(settings.data_dir / "a.wav", 2))
    assert seen[0][:3] == ("large-v3-turbo", "cuda", "float16")
    seen.clear()
    custom = Settings(data_dir=settings.data_dir, stt_model="medium")
    FasterWhisperStt(settings=custom, hardware=hw(), loader=loader).detect_language(
        wav(settings.data_dir / "a.wav", 2)
    )
    assert seen[0][:3] == ("medium", "cpu", "int8")


def test_faster_whisper_detect_language(settings: Settings, tmp_path: Path) -> None:
    stt = FasterWhisperStt(settings=settings, hardware=hw(), loader=lambda *_: FakeFwModel())
    detection = stt.detect_language(wav(tmp_path / "c.wav", 3))
    assert detection.language == "ja"
    assert detection.confidence == pytest.approx(0.9)
    assert [a.language for a in detection.alternatives] == ["ko", "zh", "en"]
    assert detection.provider == "faster-whisper"


def test_faster_whisper_transcribe_maps_segments_words_and_progress(
    settings: Settings, tmp_path: Path
) -> None:
    model = FakeFwModel()
    stt = FasterWhisperStt(settings=settings, hardware=hw(), loader=lambda *_: model)
    ticks: list[float] = []
    transcript = stt.transcribe(
        wav(tmp_path / "c.wav", 4), "ja", lambda f, _m=None: ticks.append(f)
    )
    assert [s.text for s in transcript.segments] == ["hello there", "more"]
    first = transcript.segments[0]
    assert [w.text for w in first.words] == ["hello"]  # blank word dropped
    assert first.words[0].confidence == pytest.approx(0.93)
    assert (first.avg_logprob, first.no_speech_prob, first.compression_ratio) == (-0.25, 0.02, 1.1)
    assert transcript.language == "ja"
    assert ticks == [0.5, 1.0]
    assert model.calls[0]["word_timestamps"] is True
    assert model.calls[0]["vad_filter"] is True
    assert model.calls[0]["language"] == "ja"
    assert model.calls[0]["samples"] == 4 * RATE  # a waveform, not a path


def test_faster_whisper_wraps_backend_errors_without_leaking_details(
    settings: Settings, tmp_path: Path
) -> None:
    class Boom(FakeFwModel):
        def transcribe(self, audio: Any, **kw: Any) -> tuple[Any, Any]:
            raise RuntimeError("private transcript words")

    stt = FasterWhisperStt(settings=settings, hardware=hw(), loader=lambda *_: Boom())
    with pytest.raises(ProviderError) as exc:
        stt.transcribe(wav(tmp_path / "c.wav", 1), None, no_progress)
    assert exc.value.code == ErrorCode.PROVIDER_FAILED
    assert "private" not in exc.value.message


def test_missing_optional_library_gives_install_hint(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # makes the import fail
    stt = FasterWhisperStt(settings=settings, hardware=hw())
    with pytest.raises(ProviderError) as exc:
        stt.detect_language(wav(tmp_path / "c.wav", 1))
    assert exc.value.code == ErrorCode.PROVIDER_UNAVAILABLE
    assert "scenshop[local-stt]" in exc.value.message


# ---- mlx-whisper -------------------------------------------------------------


def test_mlx_transcribe_maps_numpy_scalars_and_missing_words(
    settings: Settings, tmp_path: Path
) -> None:
    result = {
        "language": "en",
        "segments": [
            {
                "start": np.float64(0.0), "end": np.float64(2.0), "text": " Hello world ",
                "avg_logprob": -0.3, "no_speech_prob": 0.03, "compression_ratio": 1.2,
                "words": [
                    {"word": " Hello", "start": F(0.0), "end": F(0.5), "probability": 0.8},
                    {"word": " world", "start": F(0.5), "end": F(1.0), "probability": 0.9},
                ],
            },
            {"start": 2.0, "end": 3.0, "text": "bare"},
        ],
    }  # fmt: skip
    captured: dict[str, Any] = {}

    def transcribe(path: str, **kw: Any) -> dict[str, Any]:
        captured.update(kw)
        return result

    stt = MlxWhisperStt(
        settings=settings, hardware=hw(), module=SimpleNamespace(transcribe=transcribe)
    )
    transcript = stt.transcribe(wav(tmp_path / "c.wav", 3), None, no_progress)
    assert [s.text for s in transcript.segments] == ["Hello world", "bare"]
    assert [w.text for w in transcript.segments[0].words] == ["Hello", "world"]
    assert type(transcript.segments[0].start) is float
    assert transcript.language == "en"
    assert captured["word_timestamps"] is True
    assert captured["path_or_hf_repo"].startswith("mlx-community/whisper")


def test_mlx_errors_are_wrapped(settings: Settings, tmp_path: Path) -> None:
    def transcribe(*_a: Any, **_k: Any) -> None:
        raise ValueError("secret")

    stt = MlxWhisperStt(
        settings=settings, hardware=hw(), module=SimpleNamespace(transcribe=transcribe)
    )
    with pytest.raises(ProviderError) as exc:
        stt.transcribe(wav(tmp_path / "c.wav", 1), "en", no_progress)
    assert "secret" not in exc.value.message


# ---- whisperx ----------------------------------------------------------------


def test_whisperx_pipeline_and_unaligned_words(settings: Settings, tmp_path: Path) -> None:
    calls: list[str] = []

    class Pipeline:
        model = SimpleNamespace(
            detect_language=lambda audio: ("de", 0.95, [("de", 0.95), ("en", 0.03)])
        )

        def transcribe(self, audio: Any, batch_size: int, language: str | None) -> dict[str, Any]:
            calls.append(f"transcribe:{batch_size}:{language}")
            return {"language": "de", "segments": [{"start": 0.0, "end": 2.0, "text": "Hallo 2"}]}

    wx = SimpleNamespace(
        load_model=lambda *a, **k: Pipeline(),
        load_audio=lambda path: np.zeros(RATE * 3, dtype=np.float32),
        load_align_model=lambda language_code, device: (object(), {"language": language_code}),
        align=lambda segs, *a, **k: {
            "segments": [
                {
                    "start": 0.0, "end": 2.0, "text": "Hallo 2", "avg_logprob": -0.2,
                    "words": [
                        {"word": "Hallo", "start": 0.1, "end": 0.6, "score": 0.9},
                        {"word": "2"},  # unaligned numeral: no times
                    ],
                }
            ]
        },
    )  # fmt: skip
    stt = WhisperxStt(settings=settings, hardware=hw(Accelerator.CUDA), module=wx)
    detection = stt.detect_language(wav(tmp_path / "c.wav", 3))
    assert (detection.language, detection.provider) == ("de", "whisperx")
    transcript = stt.transcribe(wav(tmp_path / "c.wav", 3), None, no_progress)
    assert calls == ["transcribe:16:None"]
    assert transcript.language == "de"
    assert [w.text for w in transcript.segments[0].words] == ["Hallo"]


# ---- groq --------------------------------------------------------------------


def groq_settings(tmp_path: Path) -> Settings:
    from pydantic import SecretStr

    return Settings(data_dir=tmp_path / "d", groq_api_key=SecretStr("gsk-test"))


def groq(tmp_path: Path, handler: Any, sleeps: list[float] | None = None) -> GroqWhisperStt:
    client = httpx.Client(base_url="https://api.test/v1", transport=httpx.MockTransport(handler))
    return GroqWhisperStt(
        settings=groq_settings(tmp_path), hardware=hw(), client=client,
        sleep=(sleeps.append if sleeps is not None else lambda _s: None), work_dir=tmp_path / "w",
    )  # fmt: skip


SEG1 = {"start": 0.0, "end": 2.0, "text": " konnichiwa", "avg_logprob": -0.2,
        "no_speech_prob": 0.01, "compression_ratio": 1.0}  # fmt: skip
SEG2 = {"start": 2.5, "end": 4.0, "text": " genki", "avg_logprob": -0.3,
        "no_speech_prob": 0.02, "compression_ratio": 1.1}  # fmt: skip
VERBOSE: dict[str, Any] = {
    "language": "Japanese",
    "duration": 5.0,
    "segments": [SEG1, SEG2],
    "words": [
        {"word": "konnichiwa", "start": 0.1, "end": 1.0},
        {"word": "genki", "start": 2.6, "end": 3.2},
    ],
}


def test_groq_requires_a_key(tmp_path: Path) -> None:
    with pytest.raises(ProviderError) as exc:
        GroqWhisperStt(settings=Settings(data_dir=tmp_path), hardware=hw())
    assert exc.value.code == ErrorCode.PROVIDER_UNAVAILABLE


def test_groq_transcribe_request_and_parsing(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=VERBOSE)

    stt = groq(tmp_path, handler)
    transcript = stt.transcribe(wav(tmp_path / "a.wav", 5), None, no_progress)
    request = seen[0]
    assert request.url.path.endswith("/audio/transcriptions")
    assert request.headers["authorization"] == "Bearer gsk-test"
    body = request.content
    for needle in (b"whisper-large-v3-turbo", b"verbose_json", b'name="file"', b"word", b"segment"):
        assert needle in body
    assert [s.text for s in transcript.segments] == ["konnichiwa", "genki"]
    assert [w.text for w in transcript.segments[1].words] == ["genki"]
    assert transcript.language == "ja"


def test_groq_long_audio_is_chunked_and_offset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("scenshop.adapters.stt.groq.CHUNK_S", 2.0)
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=VERBOSE | {"segments": [SEG1], "words": []})

    transcript = groq(tmp_path, handler).transcribe(wav(tmp_path / "a.wav", 5), "ja", no_progress)
    assert calls == 3
    assert [round(s.start) for s in transcript.segments] == [0, 2, 4]
    assert [s.id for s in transcript.segments] == [0, 1, 2]


def test_groq_retries_rate_limits_then_succeeds(tmp_path: Path) -> None:
    attempts = iter([429, 503, 200])
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        status = next(attempts)
        return httpx.Response(
            status, json=VERBOSE, headers={"retry-after": "3"} if status == 429 else {}
        )

    groq(tmp_path, handler, sleeps).transcribe(wav(tmp_path / "a.wav", 1), "ja", no_progress)
    assert sleeps == [3.0, 4.0]


def test_groq_gives_up_after_retries_and_maps_errors(tmp_path: Path) -> None:
    always_500 = groq(tmp_path, lambda r: httpx.Response(500, text="oops transcript"))
    with pytest.raises(ProviderError) as exc:
        always_500.transcribe(wav(tmp_path / "a.wav", 1), "ja", no_progress)
    assert exc.value.retryable
    assert "transcript" not in exc.value.message  # response bodies are never echoed

    unauthorized = groq(tmp_path, lambda r: httpx.Response(401, json={"error": "bad key"}))
    with pytest.raises(ProviderError) as unauth:
        unauthorized.transcribe(wav(tmp_path / "a.wav", 1), "ja", no_progress)
    assert unauth.value.code == ErrorCode.PROVIDER_UNAVAILABLE


def test_groq_network_errors_are_provider_errors(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    with pytest.raises(ProviderError) as exc:
        groq(tmp_path, handler).transcribe(wav(tmp_path / "a.wav", 1), "ja", no_progress)
    assert exc.value.code == ErrorCode.PROVIDER_FAILED


def test_groq_detect_language_estimates_confidence_from_likelihood(tmp_path: Path) -> None:
    stt = groq(tmp_path, lambda r: httpx.Response(200, json=VERBOSE))
    detection = stt.detect_language(wav(tmp_path / "a.wav", 5))
    assert detection.language == "ja"
    assert 0.8 < detection.confidence < 0.99
    silent = groq(
        tmp_path, lambda r: httpx.Response(200, json={"language": "english", "segments": []})
    )
    assert silent.detect_language(wav(tmp_path / "a.wav", 1)).confidence == pytest.approx(0.2)
    unknown = groq(tmp_path, lambda r: httpx.Response(200, json={"language": "???"}))
    with pytest.raises(ProviderError):
        unknown.detect_language(wav(tmp_path / "a.wav", 1))


# ---- chunking + registry -----------------------------------------------------


def test_split_wav_offsets_and_sizes(tmp_path: Path) -> None:
    chunks = split_wav(wav(tmp_path / "a.wav", 5.0), 2.0, tmp_path / "out")
    assert [off for off, _ in chunks] == [0.0, 2.0, 4.0]
    with wave.open(str(chunks[-1][1]), "rb") as w:
        assert w.getnframes() == RATE  # the last chunk is the 1 s remainder


@pytest.mark.parametrize("name", ["faster-whisper", "mlx-whisper", "whisperx", "groq-whisper"])
def test_adapters_are_registered_as_entry_points(name: str) -> None:
    assert callable(load_provider(name))
