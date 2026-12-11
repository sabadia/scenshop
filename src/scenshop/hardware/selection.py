"""Choose concrete providers per stage from profile, hardware, keys, language and content rating.

Selection is a pure function of its inputs so ``doctor`` can show exactly what a
job would use and why a provider was rejected.
"""

import importlib.util
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel

from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.hardware import Accelerator, HardwareProfile
from scenshop.domain.jobs import ContentRating, OutputSelection, Profile, ProviderOverrides
from scenshop.domain.policy import provider_permitted
from scenshop.domain.providers import BY_NAME, ProviderInfo, ProviderKind

ModuleCheck = Callable[[str], bool]

_ACCELERATED = {Accelerator.CUDA, Accelerator.MLX, Accelerator.MPS}


def module_exists(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):  # parent package missing, e.g. "pyannote.audio"
        return False


class Rejection(BaseModel):
    name: str
    reason: str


class ProviderChoice(BaseModel):
    name: str
    reason: str
    fallbacks: list[str] = []


class Resolution(BaseModel):
    choices: dict[ProviderKind, ProviderChoice | None] = {}
    rejected: dict[ProviderKind, list[Rejection]] = {}
    problems: list[str] = []

    @property
    def ok(self) -> bool:
        return not self.problems

    def name(self, kind: ProviderKind) -> str | None:
        choice = self.choices.get(kind)
        return choice.name if choice else None


@dataclass(frozen=True)
class Context:
    hw: HardwareProfile
    settings: Settings
    profile: Profile
    rating: ContentRating = ContentRating.GENERAL
    target_lang: str = "en"
    clone_voice: bool = False
    has_module: ModuleCheck = module_exists
    has_rubberband_cli: bool = False


def availability_problems(info: ProviderInfo, ctx: Context) -> list[str]:
    problems = []
    if not set(info.accelerators) & set(ctx.hw.accelerators):
        wanted = "/".join(a.value for a in info.accelerators)
        problems.append(f"needs {wanted} hardware")
    problems += [f"missing API key {k}" for k in info.requires_keys if not ctx.settings.has_key(k)]
    problems += [
        f"python module '{m}' not installed" for m in info.python_modules if not ctx.has_module(m)
    ]
    if info.name == "rubberband" and not (
        ctx.hw.ffmpeg.has_rubberband_filter or ctx.has_rubberband_cli
    ):
        problems.append("ffmpeg has no rubberband filter and no rubberband CLI on PATH")
    return problems


def preference(kind: ProviderKind, ctx: Context) -> list[str]:
    """Candidate names in preference order, before filtering."""
    hw, profile = ctx.hw, ctx.profile
    accel = hw.preferred_accelerator
    accelerated = accel in _ACCELERATED
    apple = accel in {Accelerator.MLX, Accelerator.MPS}

    def compose(
        local: list[str], cloud: list[str], *, cloud_first_when_cpu: bool = False
    ) -> list[str]:
        if profile is Profile.LOCAL:
            return local
        if profile is Profile.CLOUD:
            return cloud + local
        if cloud_first_when_cpu and not accelerated:
            return cloud + local
        return local + cloud

    if kind is ProviderKind.STT:
        local = (
            ["mlx-whisper", "faster-whisper"]
            if apple
            else (
                ["whisperx", "faster-whisper"] if accel is Accelerator.CUDA else ["faster-whisper"]
            )
        )
        return compose(local, ["groq-whisper", "elevenlabs-scribe"], cloud_first_when_cpu=True)
    if kind is ProviderKind.DIARIZATION:
        return ["pyannote"]
    if kind is ProviderKind.SEPARATION:
        return ["audio-separator"]
    if kind is ProviderKind.TRANSLATION:
        cloud = ["anthropic-haiku", "gemini-flash", "openai-mini"]
        local = ["ollama", "madlad400"]
        return local if profile is Profile.LOCAL else cloud + local
    if kind is ProviderKind.TTS:
        local = ["chatterbox"] if ctx.clone_voice else ["kokoro", "chatterbox"]
        cloud = ["elevenlabs-tts", "google-chirp"]
        if profile is Profile.HYBRID and not accelerated and not ctx.clone_voice:
            return ["kokoro", *cloud, "chatterbox"]  # chatterbox is slow on CPU: keep it last
        return compose(local, cloud)
    return ["rubberband", "atempo"]  # TIME_STRETCH


def rank(kind: ProviderKind, ctx: Context) -> tuple[list[ProviderInfo], list[Rejection]]:
    usable: list[ProviderInfo] = []
    rejected: list[Rejection] = []
    for name in preference(kind, ctx):
        info = BY_NAME[name]
        reason = _reject_reason(info, ctx)
        if reason is None:
            usable.append(info)
        else:
            rejected.append(Rejection(name=name, reason=reason))
    return usable, rejected


def _reject_reason(info: ProviderInfo, ctx: Context) -> str | None:
    adult_ok = ctx.settings.content.adult_allowed_cloud_providers
    if not provider_permitted(info, ctx.rating, adult_ok):
        return "not permitted for adult content (see ADR 0006)"
    if info.kind is ProviderKind.TTS:
        if info.languages is not None and ctx.target_lang not in info.languages:
            return f"language '{ctx.target_lang}' not supported"
        if ctx.clone_voice and not info.supports_cloning:
            return "does not support voice cloning"
    problems = availability_problems(info, ctx)
    return "; ".join(problems) if problems else None


def required_kinds(outputs: OutputSelection) -> tuple[list[ProviderKind], list[ProviderKind]]:
    """(required, optional) provider kinds for the requested outputs."""
    required = [ProviderKind.STT, ProviderKind.TRANSLATION]
    optional: list[ProviderKind] = []
    if outputs.dub_audio:
        required += [ProviderKind.TTS, ProviderKind.TIME_STRETCH]
        optional += [ProviderKind.SEPARATION, ProviderKind.DIARIZATION]
    return required, optional


def _override_for(kind: ProviderKind, overrides: ProviderOverrides) -> str | None:
    return {
        ProviderKind.STT: overrides.stt,
        ProviderKind.DIARIZATION: overrides.diarization,
        ProviderKind.SEPARATION: overrides.separation,
        ProviderKind.TRANSLATION: overrides.translation,
        ProviderKind.TTS: overrides.tts,
        ProviderKind.TIME_STRETCH: None,
    }[kind]


SKIP = "none"  # provider override value that turns an optional stage off


def resolve(
    ctx: Context,
    outputs: OutputSelection,
    overrides: ProviderOverrides | None = None,
) -> Resolution:
    """Pick providers for ``outputs``. Explicit overrides are honoured or reported, not swapped."""
    overrides = overrides or ProviderOverrides()
    required, optional = required_kinds(outputs)
    res = Resolution()
    for kind in [*required, *optional]:
        usable, rejected = rank(kind, ctx)
        res.rejected[kind] = rejected
        forced = _override_for(kind, overrides) or _override_for(kind, ctx.settings.providers)
        if forced == SKIP:
            if kind in required:
                res.problems.append(f"the {kind.value} provider is required and cannot be disabled")
            else:
                res.choices[kind] = None  # explicitly turned off, not merely unavailable
            continue
        if forced:
            res.choices[kind], problem = _forced_choice(kind, forced, ctx)
            if problem:
                res.problems.append(problem)
            continue
        if not usable:
            res.choices[kind] = None
            why = "; ".join(f"{r.name}: {r.reason}" for r in rejected) or "no candidates"
            if kind in required:
                res.problems.append(f"no usable {kind.value} provider ({why})")
            continue
        first, rest = usable[0], usable[1:]
        res.choices[kind] = ProviderChoice(
            name=first.name,
            reason=_why(first, ctx),
            fallbacks=[p.name for p in rest],
        )
    return res


def _why(info: ProviderInfo, ctx: Context) -> str:
    where = "local" if info.local else "cloud"
    return f"{where}, {ctx.profile.value} profile, {ctx.hw.preferred_accelerator.value}"


def _forced_choice(
    kind: ProviderKind, name: str, ctx: Context
) -> tuple[ProviderChoice | None, str | None]:
    info = BY_NAME.get(name)
    if info is None or info.kind is not kind:
        return None, f"unknown {kind.value} provider '{name}'"
    reason = _reject_reason(info, ctx)
    if reason:
        return None, f"{kind.value} provider '{name}' unusable: {reason}"
    return ProviderChoice(name=name, reason="explicit override"), None


def require_resolution(res: Resolution) -> Resolution:
    """Raise a user-presentable error when a required provider could not be chosen."""
    if res.problems:
        raise ScenshopError("; ".join(res.problems), code=ErrorCode.PROVIDER_UNAVAILABLE)
    return res
