"""TTS adapters: ElevenLabs against a mocked transport, Kokoro with a fake engine."""

import hashlib
import json
import sys
import types
import wave
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from pydantic import SecretStr

from scenshop.adapters.tts import kokoro
from scenshop.adapters.tts._common import alternate_genders, clean_text, write_float_wav
from scenshop.adapters.tts.elevenlabs import SAMPLE_RATE, ElevenLabsSynthesizer
from scenshop.adapters.tts.kokoro import KokoroSynthesizer, ensure_model_files, voices_for
from scenshop.config.settings import Settings
from scenshop.domain.audio import VoiceInfo
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import FfmpegCapabilities, HardwareProfile

HW = HardwareProfile(
    system="X", machine="y", cpu_count=4, ffmpeg=FfmpegCapabilities(path="f", ffprobe_path="p")
)
SECRET_TEXT = "ultra private dialogue 12345"


def wav_info(path: Path) -> tuple[int, int, float]:
    with wave.open(str(path)) as w:
        return w.getnchannels(), w.getframerate(), w.getnframes() / w.getframerate()


# ---- shared helpers ----------------------------------------------------------------------------


def test_clean_text_collapses_whitespace_and_rejects_empty() -> None:
    assert clean_text("  hello \n  world ") == "hello world"
    with pytest.raises(ProviderError) as exc:
        clean_text("  \n ")
    assert exc.value.code is ErrorCode.INVALID_REQUEST


def test_write_float_wav_clips_and_reports_duration(tmp_path: Path) -> None:
    samples = np.array([0.0, 2.0, -2.0, 0.5], dtype=np.float32)
    duration = write_float_wav(tmp_path / "a.wav", samples, 4)
    assert duration == pytest.approx(1.0)
    with wave.open(str(tmp_path / "a.wav")) as w:
        data = np.frombuffer(w.readframes(4), dtype="<i2")
    assert data.tolist() == [0, 32767, -32767, 16383]  # clipped, not wrapped


def test_alternate_genders_interleaves() -> None:
    voices = [VoiceInfo(id=i, language="en", gender=g) for i, g in
              [("f1", "female"), ("f2", "female"), ("m1", "male"), ("f3", "female")]]  # fmt: skip
    assert [v.id for v in alternate_genders(voices)] == ["f1", "m1", "f2", "f3"]


# ---- ElevenLabs --------------------------------------------------------------------------------


def eleven(handler, settings: Settings, sleeps: list[float] | None = None) -> ElevenLabsSynthesizer:
    settings = settings.model_copy(update={"elevenlabs_api_key": SecretStr("xi-secret")})
    client = httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(handler))
    return ElevenLabsSynthesizer(
        settings=settings,
        hardware=HW,
        client=client,
        sleep=(sleeps if sleeps is not None else []).append,
    )


def pcm(seconds: float) -> bytes:
    return b"\x01\x00" * int(SAMPLE_RATE * seconds)


def test_elevenlabs_request_shape_and_wav_output(settings: Settings, tmp_path: Path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=pcm(1.5))

    synth = eleven(handler, settings)
    clip = synth.synthesize("Hola   mundo", voice="EXAVITQu4vr4xnSDxMaL", language="es",
                            out_path=tmp_path / "c.wav", unit_id=7)  # fmt: skip
    request = seen[0]
    assert request.url.path == "/v1/text-to-speech/EXAVITQu4vr4xnSDxMaL"
    assert request.url.params["output_format"] == "pcm_24000"
    assert request.headers["xi-api-key"] == "xi-secret"
    assert json.loads(request.content) == {
        "text": "Hola mundo", "model_id": "eleven_flash_v2_5", "language_code": "es",
    }  # fmt: skip
    assert clip.duration_s == pytest.approx(1.5)
    assert wav_info(tmp_path / "c.wav") == (1, SAMPLE_RATE, pytest.approx(1.5))
    assert (clip.unit_id, clip.provider) == (7, "elevenlabs-tts")


def test_elevenlabs_usage_counts_characters_and_estimates_cost(
    settings: Settings, tmp_path: Path
) -> None:
    synth = eleven(lambda _r: httpx.Response(200, content=pcm(0.5)), settings)
    assert synth.usage() == []
    for i, text in enumerate(["abcd", "efghij"]):
        synth.synthesize(text, voice="v1", language="en", out_path=tmp_path / f"{i}.wav", unit_id=i)
    (usage,) = synth.usage()
    assert (usage.requests, usage.characters) == (2, 10)
    assert usage.cost_usd == pytest.approx(10 * 0.00004)


def test_elevenlabs_retries_rate_limits_then_succeeds(settings: Settings, tmp_path: Path) -> None:
    replies = iter([httpx.Response(429, headers={"retry-after": "3"}), httpx.Response(503),
                    httpx.Response(200, content=pcm(0.2))])  # fmt: skip
    sleeps: list[float] = []
    synth = eleven(lambda _r: next(replies), settings, sleeps)
    synth.synthesize("hi", voice="v1", language="en", out_path=tmp_path / "a.wav", unit_id=1)
    assert sleeps == [3.0, 4.0]  # honours retry-after, then exponential backoff


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, ErrorCode.PROVIDER_UNAVAILABLE),
        (402, ErrorCode.COST_LIMIT_EXCEEDED),
        (400, ErrorCode.PROVIDER_FAILED),
        (500, ErrorCode.PROVIDER_FAILED),
    ],
)
def test_elevenlabs_errors_are_typed_and_never_quote_the_text(
    settings: Settings, tmp_path: Path, status: int, code: ErrorCode
) -> None:
    body = json.dumps({"detail": f"bad input: {SECRET_TEXT}"})
    synth = eleven(lambda _r: httpx.Response(status, text=body), settings, [])
    with pytest.raises(ProviderError) as exc:
        synth.synthesize(
            SECRET_TEXT, voice="v1", language="en", out_path=tmp_path / "a.wav", unit_id=1
        )
    assert exc.value.code is code
    assert SECRET_TEXT not in exc.value.message
    assert "xi-secret" not in exc.value.message


def test_elevenlabs_network_failure_is_retryable(settings: Settings, tmp_path: Path) -> None:
    def boom(_r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    synth = eleven(boom, settings, [])
    with pytest.raises(ProviderError) as exc:
        synth.synthesize("hi", voice="v1", language="en", out_path=tmp_path / "a.wav", unit_id=1)
    assert exc.value.retryable


def test_elevenlabs_rejects_malformed_audio_and_odd_voice_ids(
    settings: Settings, tmp_path: Path
) -> None:
    synth = eleven(lambda _r: httpx.Response(200, content=b"abc"), settings)
    with pytest.raises(ProviderError, match="malformed"):
        synth.synthesize("hi", voice="v1", language="en", out_path=tmp_path / "a.wav", unit_id=1)
    with pytest.raises(ProviderError, match="voice id"):
        synth.synthesize("hi", voice="../x", language="en", out_path=tmp_path / "a.wav", unit_id=1)


def test_elevenlabs_needs_a_key_and_lists_voices_for_supported_languages(
    settings: Settings,
) -> None:
    with pytest.raises(ProviderError) as exc:
        ElevenLabsSynthesizer(settings=settings, hardware=HW)
    assert exc.value.code is ErrorCode.PROVIDER_UNAVAILABLE
    synth = eleven(lambda _r: httpx.Response(200), settings)
    voices = synth.voices("de")
    assert [v.gender for v in voices[:2]] == ["female", "male"]
    assert synth.voices("xx") == []


# ---- Kokoro ------------------------------------------------------------------------------------

AVAILABLE = [
    "af_heart",
    "am_michael",
    "bf_emma",
    "bm_george",
    "ef_dora",
    "jf_alpha",
    "zm_yunxi",
    "junk",
]


def test_kokoro_voice_selection_per_language() -> None:
    en = voices_for("en", AVAILABLE)
    assert {v.id for v in en} == {"af_heart", "am_michael", "bf_emma", "bm_george"}  # US + GB
    assert [v.gender for v in en[:2]] == ["female", "male"]
    assert [v.id for v in voices_for("es", AVAILABLE)] == ["ef_dora"]
    assert [v.id for v in voices_for("zh", AVAILABLE)] == ["zm_yunxi"]
    assert voices_for("de", AVAILABLE) == []  # not covered: the router falls back elsewhere


class FakeEngine:
    def __init__(self, model: str, voices: str) -> None:
        self.args = (model, voices)
        self.calls: list[dict[str, Any]] = []

    def get_voices(self) -> list[str]:
        return AVAILABLE

    def create(self, text: str, voice: str, lang: str) -> tuple[np.ndarray, int]:
        if voice == "bad":
            raise ValueError(f"Voice bad not found; text was {text}")
        self.calls.append({"text": text, "voice": voice, "lang": lang})
        return np.full(12000, 0.25, dtype=np.float32), 24000


@pytest.fixture
def fake_kokoro(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    module = types.SimpleNamespace(Kokoro=FakeEngine)
    monkeypatch.setitem(sys.modules, "kokoro_onnx", module)
    folder = tmp_path / "models"
    folder.mkdir()
    for name in kokoro.FILES:
        (folder / name).write_bytes(b"x")  # present, so nothing is downloaded
    return folder


def test_kokoro_synthesizes_with_language_tag_and_voice(
    fake_kokoro: Path, settings: Settings, tmp_path: Path
) -> None:
    synth = KokoroSynthesizer(
        settings=settings.model_copy(update={"kokoro_model_dir": fake_kokoro}), hardware=HW
    )
    clip = synth.synthesize("  Bonjour  tout\nle monde ", voice="ff_siwis", language="fr",
                            out_path=tmp_path / "o.wav", unit_id=3)  # fmt: skip
    assert synth._engine.calls == [
        {"text": "Bonjour tout le monde", "voice": "ff_siwis", "lang": "fr-fr"}
    ]
    assert clip.duration_s == pytest.approx(0.5)
    assert wav_info(tmp_path / "o.wav") == (1, 24000, pytest.approx(0.5))
    assert [v.id for v in synth.voices("en")][:1] == ["af_heart"]


def test_kokoro_errors_do_not_echo_text_and_unsupported_language_is_unavailable(
    fake_kokoro: Path, settings: Settings, tmp_path: Path
) -> None:
    synth = KokoroSynthesizer(
        settings=settings.model_copy(update={"kokoro_model_dir": fake_kokoro}), hardware=HW
    )
    with pytest.raises(ProviderError) as exc:
        synth.synthesize(
            SECRET_TEXT, voice="bad", language="en", out_path=tmp_path / "o.wav", unit_id=1
        )
    assert exc.value.code is ErrorCode.PROVIDER_FAILED
    assert SECRET_TEXT not in exc.value.message
    with pytest.raises(ProviderError) as unsupported:
        synth.synthesize("hallo", voice="x", language="de", out_path=tmp_path / "o.wav", unit_id=1)
    assert unsupported.value.code is ErrorCode.PROVIDER_UNAVAILABLE


def test_kokoro_without_the_extra_installed_gives_an_install_hint(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, tmp_path: Path
) -> None:
    monkeypatch.setitem(sys.modules, "kokoro_onnx", None)  # simulates a missing package
    synth = KokoroSynthesizer(
        settings=settings.model_copy(update={"kokoro_model_dir": tmp_path}), hardware=HW
    )
    with pytest.raises(ProviderError, match="uv sync --extra local-tts"):
        synth.voices("en")


# ---- Kokoro model download ---------------------------------------------------------------------


@pytest.fixture
def small_release(monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    payload = {"kokoro-v1.0.onnx": b"model-bytes", "voices-v1.0.bin": b"voice-bytes"}
    monkeypatch.setattr(
        kokoro, "FILES",
        {n: (len(b), hashlib.sha256(b).hexdigest()) for n, b in payload.items()},
    )  # fmt: skip
    return payload


def served(payload: dict[str, bytes], *, corrupt: bool = False) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        data = payload[name]
        return httpx.Response(200, content=data[::-1] if corrupt else data)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_download_verifies_and_is_skipped_when_files_exist(
    small_release: dict[str, bytes], tmp_path: Path
) -> None:
    model, voices = ensure_model_files(tmp_path / "k", client=served(small_release))
    assert (model.read_bytes(), voices.read_bytes()) == (b"model-bytes", b"voice-bytes")
    assert not list((tmp_path / "k").glob("*.part"))

    def never(_r: httpx.Request) -> httpx.Response:
        pytest.fail("must not download again")

    ensure_model_files(tmp_path / "k", client=httpx.Client(transport=httpx.MockTransport(never)))


def test_tampered_download_is_rejected_and_leaves_nothing_behind(
    small_release: dict[str, bytes], tmp_path: Path
) -> None:
    with pytest.raises(ProviderError, match="verification") as exc:
        ensure_model_files(tmp_path / "k", client=served(small_release, corrupt=True))
    assert exc.value.code is ErrorCode.PROVIDER_FAILED
    assert list((tmp_path / "k").iterdir()) == []


def test_download_failure_and_offline_mode(small_release: dict[str, bytes], tmp_path: Path) -> None:
    down = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(503)))
    with pytest.raises(ProviderError) as exc:
        ensure_model_files(tmp_path / "k", client=down)
    assert exc.value.retryable
    with pytest.raises(ProviderError, match="missing"):
        ensure_model_files(tmp_path / "other", download=False)


@pytest.mark.parametrize("name", ["kokoro", "elevenlabs-tts", "rubberband", "atempo"])
def test_audio_adapters_are_registered_as_entry_points(name: str) -> None:
    from scenshop.services.registry import load_provider

    assert callable(load_provider(name))


# ---- ElevenLabs voice cloning -----------------------------------------------------------------


def reference_clip(tmp_path: Path) -> Path:
    clip = tmp_path / "ref.wav"
    clip.write_bytes(b"RIFF....WAVEfmt ")
    return clip


def test_clone_voice_posts_the_reference_and_returns_the_voice_id(
    settings: Settings, tmp_path: Path
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"voice_id": "abc123", "requires_verification": False})

    voice = eleven(handler, settings).clone_voice(reference_clip(tmp_path), name="scenshop-x")
    assert voice == "abc123"
    request = seen[0]
    assert (request.method, request.url.path) == ("POST", "/v1/voices/add")
    assert request.headers["xi-api-key"] == "xi-secret"
    assert request.headers["content-type"].startswith("multipart/form-data")
    body = request.read()
    assert b'name="name"' in body
    assert b"scenshop-x" in body
    assert b'name="files"' in body
    assert b"RIFF....WAVEfmt " in body


def test_delete_voice_uses_the_delete_endpoint_and_tolerates_missing_voices(
    settings: Settings,
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(404 if len(seen) == 2 else 200, json={"status": "ok"})

    synth = eleven(handler, settings)
    synth.delete_voice("abc123")
    synth.delete_voice("abc123")  # already gone: not an error
    assert [(r.method, r.url.path) for r in seen] == [("DELETE", "/v1/voices/abc123")] * 2


def test_delete_voice_rejects_ids_that_could_escape_the_path(settings: Settings) -> None:
    synth = eleven(lambda _r: httpx.Response(200), settings)
    with pytest.raises(ProviderError):
        synth.delete_voice("../voices/other")


def test_a_blocked_clone_is_reported_as_a_cloning_refusal_without_the_response_body(
    settings: Settings, tmp_path: Path
) -> None:
    def handler(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": {"data": {"library_voice_id": "SECRET"}}})

    with pytest.raises(ProviderError) as exc:
        eleven(handler, settings).clone_voice(reference_clip(tmp_path), name="n")
    assert exc.value.code is ErrorCode.CLONING_NOT_ALLOWED
    assert "SECRET" not in str(exc.value)


def test_a_plan_without_cloning_is_a_clear_refusal_not_a_generic_failure(
    settings: Settings, tmp_path: Path
) -> None:
    # What a free ElevenLabs account really answers (HTTP 400, not 403).
    body = {
        "detail": {
            "type": "payment_required",
            "code": "paid_plan_required",
            "message": "Your subscription does not include instant voice cloning. SECRET",
            "status": "can_not_use_instant_voice_cloning",
        }
    }
    with pytest.raises(ProviderError) as exc:
        eleven(lambda _r: httpx.Response(400, json=body), settings).clone_voice(
            reference_clip(tmp_path), name="n"
        )
    assert exc.value.code is ErrorCode.CLONING_NOT_ALLOWED
    assert "plan" in str(exc.value)
    assert "SECRET" not in str(exc.value)


def test_other_bad_requests_while_cloning_stay_generic_provider_failures(
    settings: Settings, tmp_path: Path
) -> None:
    with pytest.raises(ProviderError) as exc:
        eleven(lambda _r: httpx.Response(400, json={"detail": "nope"}), settings).clone_voice(
            reference_clip(tmp_path), name="n"
        )
    assert exc.value.code is ErrorCode.PROVIDER_FAILED


def test_a_voice_that_needs_verification_is_deleted_and_refused(
    settings: Settings, tmp_path: Path
) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        return httpx.Response(200, json={"voice_id": "v1", "requires_verification": True})

    with pytest.raises(ProviderError):
        eleven(handler, settings).clone_voice(reference_clip(tmp_path), name="n")
    assert calls == ["POST", "DELETE"]


@pytest.mark.parametrize("payload", [{}, {"voice_id": 5}, {"voice_id": "a/b"}, "nope"])
def test_malformed_clone_responses_are_provider_errors(
    settings: Settings, tmp_path: Path, payload: object
) -> None:
    with pytest.raises(ProviderError):
        eleven(lambda _r: httpx.Response(200, json=payload), settings).clone_voice(
            reference_clip(tmp_path), name="n"
        )


def test_clone_requests_are_retried_on_transient_errors(settings: Settings, tmp_path: Path) -> None:
    attempts: list[int] = []
    sleeps: list[float] = []

    def handler(_r: httpx.Request) -> httpx.Response:
        attempts.append(1)
        if len(attempts) < 3:
            return httpx.Response(503)
        return httpx.Response(200, json={"voice_id": "ok1"})

    voice = eleven(handler, settings, sleeps).clone_voice(reference_clip(tmp_path), name="n")
    assert voice == "ok1"
    assert len(sleeps) == 2
