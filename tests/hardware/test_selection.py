from typing import Any

import pytest
from pydantic import SecretStr

from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.hardware import Accelerator, FfmpegCapabilities, HardwareProfile
from scenshop.domain.jobs import (
    ContentRating,
    DubRequest,
    OutputSelection,
    Profile,
    ProviderOverrides,
)
from scenshop.domain.policy import ensure_cloning_allowed, provider_permitted
from scenshop.domain.providers import BY_NAME, ProviderKind
from scenshop.hardware.selection import (
    Context,
    ProviderChoice,
    Resolution,
    require_resolution,
    resolve,
)

ALL_MODULES = {
    "whisperx", "mlx_whisper", "faster_whisper", "httpx", "pyannote.audio", "audio_separator",
    "pydantic_ai", "ctranslate2", "sentencepiece", "kokoro_onnx", "chatterbox",
}  # fmt: skip
FFMPEG = FfmpegCapabilities(
    path="/bin/ffmpeg", ffprobe_path="/bin/ffprobe", has_rubberband_filter=True
)
BOTH = OutputSelection(dub_audio=True, subtitles=True)
SUBS = OutputSelection(subtitles=True)


def hw(*accel: Accelerator) -> HardwareProfile:
    return HardwareProfile(
        system="X", machine="y", cpu_count=8, accelerators=[*accel, Accelerator.CPU], ffmpeg=FFMPEG
    )


CPU = hw()
CUDA = hw(Accelerator.CUDA)
APPLE = hw(Accelerator.MLX, Accelerator.MPS)


def ctx(
    hardware: HardwareProfile = CPU,
    *,
    profile: Profile = Profile.HYBRID,
    rating: ContentRating = ContentRating.GENERAL,
    modules: set[str] | None = None,
    target: str = "en",
    clone: bool = False,
    **settings_kw: Any,
) -> Context:
    mods = ALL_MODULES if modules is None else modules
    return Context(
        hw=hardware,
        settings=Settings(**settings_kw),
        profile=profile,
        rating=rating,
        target_lang=target,
        clone_voice=clone,
        has_module=lambda m: m in mods,
    )


def key(name: str) -> SecretStr:
    return SecretStr("test-key")


def chosen(res: Resolution, kind: ProviderKind) -> str | None:
    return res.name(kind)


def need(res: Resolution, kind: ProviderKind) -> ProviderChoice:
    choice = res.choices[kind]
    assert choice is not None
    return choice


def test_stt_by_accelerator_local_profile() -> None:
    assert chosen(resolve(ctx(CUDA, profile=Profile.LOCAL), SUBS), ProviderKind.STT) == "whisperx"
    assert (
        chosen(resolve(ctx(APPLE, profile=Profile.LOCAL), SUBS), ProviderKind.STT) == "mlx-whisper"
    )
    assert (
        chosen(resolve(ctx(CPU, profile=Profile.LOCAL), SUBS), ProviderKind.STT) == "faster-whisper"
    )


def test_hybrid_cpu_only_prefers_cloud_stt_when_key_present() -> None:
    res = resolve(ctx(CPU, groq_api_key=key("g")), SUBS)
    assert chosen(res, ProviderKind.STT) == "groq-whisper"
    assert need(res, ProviderKind.STT).fallbacks == ["faster-whisper"]


def test_hybrid_cpu_only_without_key_uses_local_stt() -> None:
    assert chosen(resolve(ctx(CPU), SUBS), ProviderKind.STT) == "faster-whisper"


def test_hybrid_with_gpu_prefers_local_stt_even_with_cloud_key() -> None:
    res = resolve(ctx(CUDA, groq_api_key=key("g")), SUBS)
    assert chosen(res, ProviderKind.STT) == "whisperx"


def test_cloud_profile_prefers_cloud() -> None:
    res = resolve(ctx(CUDA, profile=Profile.CLOUD, groq_api_key=key("g")), SUBS)
    assert chosen(res, ProviderKind.STT) == "groq-whisper"


def test_translation_prefers_cheap_cloud_then_local_fallbacks() -> None:
    res = resolve(ctx(CPU, anthropic_api_key=key("a")), SUBS)
    choice = res.choices[ProviderKind.TRANSLATION]
    assert choice is not None
    assert choice.name == "anthropic-haiku"
    assert choice.fallbacks == ["ollama", "madlad400"]


def test_local_profile_never_uses_cloud_translation() -> None:
    res = resolve(ctx(CPU, profile=Profile.LOCAL, anthropic_api_key=key("a")), SUBS)
    assert chosen(res, ProviderKind.TRANSLATION) == "ollama"


def test_adult_job_never_routes_to_cloud_by_default() -> None:
    res = resolve(
        ctx(CPU, rating=ContentRating.ADULT, groq_api_key=key("g"), anthropic_api_key=key("a"),
            elevenlabs_api_key=key("e")),
        BOTH,
    )  # fmt: skip
    assert chosen(res, ProviderKind.STT) == "faster-whisper"
    assert chosen(res, ProviderKind.TRANSLATION) == "ollama"
    assert chosen(res, ProviderKind.TTS) == "kokoro"
    for kind, choice in res.choices.items():
        if choice is None:  # optional stages (diarization needs an HF token) may be unresolved
            assert kind in {ProviderKind.SEPARATION, ProviderKind.DIARIZATION}
            continue
        assert BY_NAME[choice.name].local, (kind, choice.name)
        for fb in choice.fallbacks:
            assert BY_NAME[fb].local, (kind, fb)
    rejected = {r.name: r.reason for r in res.rejected[ProviderKind.TRANSLATION]}
    assert "adult" in rejected["anthropic-haiku"]


def test_operator_can_opt_a_reviewed_cloud_provider_into_adult_jobs() -> None:
    from scenshop.config.settings import ContentSettings

    c = ctx(
        CPU,
        rating=ContentRating.ADULT,
        anthropic_api_key=key("a"),
        content=ContentSettings(adult_allowed_cloud_providers=["anthropic-haiku"]),
    )
    assert chosen(resolve(c, SUBS), ProviderKind.TRANSLATION) == "anthropic-haiku"


def test_adult_translation_lists_madlad_as_the_refusal_free_fallback() -> None:
    res = resolve(
        ctx(CPU, rating=ContentRating.ADULT, modules={"ctranslate2", "sentencepiece"}), SUBS
    )
    choice = res.choices[ProviderKind.TRANSLATION]
    assert choice is not None
    assert (choice.name, choice.fallbacks) == ("ollama", ["madlad400"])


def test_madlad_needs_both_ctranslate2_and_sentencepiece() -> None:
    res = resolve(ctx(CPU, rating=ContentRating.ADULT, modules={"ctranslate2"}), SUBS)
    choice = res.choices[ProviderKind.TRANSLATION]
    assert choice is not None
    assert choice.fallbacks == []


def test_tts_language_filter_and_cpu_demotion() -> None:
    en = resolve(ctx(CPU, elevenlabs_api_key=key("e")), BOTH)
    assert chosen(en, ProviderKind.TTS) == "kokoro"
    assert need(en, ProviderKind.TTS).fallbacks == ["elevenlabs-tts", "chatterbox"]
    ko = resolve(ctx(CPU, target="ko", elevenlabs_api_key=key("e")), BOTH)
    assert chosen(ko, ProviderKind.TTS) == "elevenlabs-tts"  # kokoro lacks Korean
    rejected = {r.name: r.reason for r in ko.rejected[ProviderKind.TTS]}
    assert "not supported" in rejected["kokoro"]


def test_tts_prefers_chatterbox_on_gpu_for_uncovered_language() -> None:
    res = resolve(ctx(CUDA, target="ko"), BOTH)
    assert chosen(res, ProviderKind.TTS) == "chatterbox"


def test_clone_requires_cloning_capable_provider() -> None:
    res = resolve(ctx(CUDA, clone=True), BOTH)
    assert chosen(res, ProviderKind.TTS) == "chatterbox"
    no_clone_modules = ALL_MODULES - {"chatterbox"}
    res = resolve(ctx(CUDA, clone=True, modules=no_clone_modules), BOTH)
    assert chosen(res, ProviderKind.TTS) is None
    assert any("tts" in p for p in res.problems)


def test_subtitles_only_does_not_require_tts_or_separation() -> None:
    res = resolve(ctx(CPU), SUBS)
    assert ProviderKind.TTS not in res.choices
    assert ProviderKind.SEPARATION not in res.choices


def test_dub_requires_tts_and_marks_separation_optional() -> None:
    res = resolve(
        ctx(CPU, modules={"faster_whisper", "ollama", "pydantic_ai", "kokoro_onnx"}), BOTH
    )
    assert chosen(res, ProviderKind.TTS) == "kokoro"
    assert res.choices[ProviderKind.SEPARATION] is None
    assert res.ok  # separation/diarization are optional


def test_missing_required_provider_is_a_problem() -> None:
    res = resolve(ctx(CPU, modules=set()), SUBS)
    assert not res.ok
    with pytest.raises(ScenshopError) as exc:
        require_resolution(res)
    assert exc.value.code == ErrorCode.PROVIDER_UNAVAILABLE


def test_time_stretch_falls_back_to_atempo_without_rubberband() -> None:
    no_rb = HardwareProfile(
        system="X", machine="y", cpu_count=1,
        ffmpeg=FfmpegCapabilities(path="/f", ffprobe_path="/p", has_rubberband_filter=False),
    )  # fmt: skip
    res = resolve(ctx(no_rb), BOTH)
    assert chosen(res, ProviderKind.TIME_STRETCH) == "atempo"
    assert chosen(resolve(ctx(CPU), BOTH), ProviderKind.TIME_STRETCH) == "rubberband"


def test_override_is_honoured_or_reported_never_swapped() -> None:
    ok = resolve(ctx(CPU), SUBS, ProviderOverrides(stt="faster-whisper"))
    assert need(ok, ProviderKind.STT).reason == "explicit override"
    unavailable = resolve(ctx(CPU), SUBS, ProviderOverrides(stt="groq-whisper"))
    assert unavailable.choices[ProviderKind.STT] is None
    assert any("groq-whisper" in p and "API key" in p for p in unavailable.problems)
    unknown = resolve(ctx(CPU), SUBS, ProviderOverrides(stt="nope"))
    assert any("unknown stt provider" in p for p in unknown.problems)
    wrong_kind = resolve(ctx(CPU), SUBS, ProviderOverrides(stt="kokoro"))
    assert any("unknown stt provider" in p for p in wrong_kind.problems)


def test_override_cannot_force_cloud_provider_on_adult_job() -> None:
    c = ctx(CPU, rating=ContentRating.ADULT, groq_api_key=key("g"))
    res = resolve(c, SUBS, ProviderOverrides(stt="groq-whisper"))
    assert res.choices[ProviderKind.STT] is None
    assert any("adult" in p for p in res.problems)


def test_settings_level_override_applies() -> None:
    res = resolve(ctx(CPU, providers=ProviderOverrides(stt="faster-whisper")), SUBS)
    assert need(res, ProviderKind.STT).reason == "explicit override"


# ---- policy ----------------------------------------------------------------


def test_provider_permitted_rules() -> None:
    local = BY_NAME["kokoro"]
    cloud = BY_NAME["elevenlabs-tts"]
    assert provider_permitted(cloud, ContentRating.GENERAL)
    assert provider_permitted(local, ContentRating.ADULT)
    assert not provider_permitted(cloud, ContentRating.ADULT)
    assert provider_permitted(cloud, ContentRating.ADULT, ["elevenlabs-tts"])


def _request(**kw: Any) -> DubRequest:
    fields: dict[str, Any] = {
        "input_path": None,
        "media_id": "m",
        "outputs": OutputSelection(dub_audio=True),
        "clone_voice": False,
        "consent_acknowledged": False,
        "content_rating": ContentRating.GENERAL,
    }
    # model_construct bypasses the request validators so the service-level guard is tested alone
    return DubRequest.model_construct(**{**fields, **kw})


def test_ensure_cloning_allowed() -> None:
    ensure_cloning_allowed(_request())  # no cloning requested: fine
    ensure_cloning_allowed(_request(clone_voice=True, consent_acknowledged=True))
    with pytest.raises(ScenshopError) as no_consent:
        ensure_cloning_allowed(_request(clone_voice=True))
    assert no_consent.value.code == ErrorCode.CLONING_NOT_ALLOWED
    with pytest.raises(ScenshopError) as adult:
        ensure_cloning_allowed(
            _request(
                clone_voice=True, consent_acknowledged=True, content_rating=ContentRating.ADULT
            )
        )
    assert adult.value.code == ErrorCode.CLONING_NOT_ALLOWED


def test_optional_stages_can_be_switched_off_with_none() -> None:
    res = resolve(ctx(CPU), BOTH, ProviderOverrides(separation="none", diarization="none"))
    assert chosen(res, ProviderKind.SEPARATION) is None
    assert chosen(res, ProviderKind.DIARIZATION) is None
    assert not res.problems  # turned off on purpose is not a problem
    assert chosen(res, ProviderKind.TTS) is not None  # the rest is untouched
    default = resolve(ctx(CPU), BOTH)
    assert chosen(default, ProviderKind.SEPARATION) == "audio-separator"


def test_a_required_stage_cannot_be_switched_off() -> None:
    res = resolve(ctx(CPU), BOTH, ProviderOverrides(tts="none"))
    assert any("tts provider is required" in p for p in res.problems)
    with pytest.raises(ScenshopError):
        require_resolution(res)


def test_none_also_works_from_settings() -> None:
    res = resolve(ctx(CPU, providers=ProviderOverrides(separation="none")), BOTH)
    assert chosen(res, ProviderKind.SEPARATION) is None
