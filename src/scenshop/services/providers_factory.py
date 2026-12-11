"""Turn a request into concrete provider instances (real, or fakes for tests and demos)."""

import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ProviderError, ScenshopError
from scenshop.domain.hardware import HardwareProfile
from scenshop.domain.jobs import DubRequest, OutputSelection
from scenshop.domain.providers import BY_NAME, ProviderKind
from scenshop.hardware.selection import (
    Context,
    ProviderChoice,
    module_exists,
    require_resolution,
    resolve,
)
from scenshop.ports.providers import Providers
from scenshop.ports.speech import SpeechToText
from scenshop.services.registry import load_provider
from scenshop.translate.chain import ChainTranslator, Member
from scenshop.translate.ledger import CostLedger

if TYPE_CHECKING:
    from scenshop.services.container import Container


def build_providers(
    settings: Settings,
    request: DubRequest,
    container: "Container | None" = None,
    *,
    only: frozenset[ProviderKind] | None = None,
) -> Providers:
    """Instantiate providers for ``request``; ``only`` restricts which kinds are required."""
    if settings.fake_providers:
        factory = load_provider("fake-providers")
        return factory(separation=request.outputs.dub_audio)  # type: ignore[no-any-return]

    if container is None:
        from scenshop.services.container import Container

        container = Container(settings)
    hardware = container.hardware
    ctx = Context(
        hw=hardware,
        settings=settings,
        profile=request.profile or settings.profile,
        rating=request.content_rating,
        target_lang=request.target_lang,
        clone_voice=request.clone_voice,
        has_module=module_exists,
        has_rubberband_cli=shutil.which("rubberband") is not None,
    )
    overrides = request.providers.model_copy()
    resolution = resolve(ctx, request.outputs, overrides)
    if only is None:
        require_resolution(resolution)
    else:
        relevant = [
            problem
            for problem in resolution.problems
            if any(f"{kind.value} provider" in problem for kind in only)
        ]
        if relevant:
            raise ScenshopError("; ".join(relevant), code=ErrorCode.PROVIDER_UNAVAILABLE)

    def make(kind: ProviderKind):
        choice = resolution.choices.get(kind)
        if choice is None or (only is not None and kind not in only):
            return None
        if kind is ProviderKind.TRANSLATION:
            return _translator_chain(choice, settings, hardware, request.max_cost_usd)
        return load_provider(choice.name)(settings=settings, hardware=hardware)

    return Providers(
        toolkit=container.media_toolkit,
        stt=make(ProviderKind.STT),
        diarizer=make(ProviderKind.DIARIZATION),
        separator=make(ProviderKind.SEPARATION),
        translator=make(ProviderKind.TRANSLATION),
        synthesizer=make(ProviderKind.TTS),
        stretcher=make(ProviderKind.TIME_STRETCH),
    )


def build_stt(settings: Settings, container: "Container | None" = None) -> SpeechToText:
    """Just the speech-to-text provider (used by ``inspect --detect``)."""
    probe = DubRequest(
        input_path=Path("probe.wav"),
        outputs=OutputSelection(subtitles=True),
        content_rating=settings.content.default_rating,
    )
    providers = build_providers(settings, probe, container, only=frozenset({ProviderKind.STT}))
    return providers.need(providers.stt, "speech-to-text")


def _translator_chain(
    choice: ProviderChoice,
    settings: Settings,
    hardware: HardwareProfile,
    max_cost_usd: float | None,
) -> ChainTranslator:
    """The chosen translator first, then every permitted fallback that can be constructed."""
    members: list[Member] = []
    for position, name in enumerate([choice.name, *choice.fallbacks]):
        try:
            translator = load_provider(name)(settings=settings, hardware=hardware)
        except ProviderError:
            if position == 0:
                raise
            continue  # a fallback that is not configured is simply not in the chain
        info = BY_NAME[name]
        members.append(Member(translator, info.allows_explicit_content, info.local))
    return ChainTranslator(members, CostLedger(max_cost_usd))
