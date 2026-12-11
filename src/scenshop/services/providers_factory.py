"""Turn a request into concrete provider instances (real, or fakes for tests and demos)."""

import shutil
from typing import TYPE_CHECKING

from scenshop.config.settings import Settings
from scenshop.domain.jobs import DubRequest
from scenshop.domain.providers import ProviderKind
from scenshop.hardware.selection import Context, module_exists, require_resolution, resolve
from scenshop.ports.providers import Providers
from scenshop.services.registry import load_provider

if TYPE_CHECKING:
    from scenshop.services.container import Container


def build_providers(
    settings: Settings, request: DubRequest, container: "Container | None" = None
) -> Providers:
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
    require_resolution(resolution)

    def make(kind: ProviderKind):
        choice = resolution.choices.get(kind)
        if choice is None:
            return None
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
