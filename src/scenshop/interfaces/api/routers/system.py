"""Health, system report and catalogues."""

from typing import Annotated

from fastapi import APIRouter, Query

from scenshop import __version__
from scenshop.domain.language import supported_languages
from scenshop.interfaces.api.deps import AppContainer
from scenshop.interfaces.api.schemas import Health, LanguageView, VoiceView
from scenshop.services import voices as voices_service
from scenshop.services.system import SystemReport, build_report

public = APIRouter(tags=["system"])
protected = APIRouter(tags=["system"])


@public.get("/health", summary="Liveness probe (no authentication)")
def health() -> Health:
    return Health(version=__version__)


@protected.get("/system", summary="Hardware, providers and what a job would use")
def system_report(container: AppContainer) -> SystemReport:
    return build_report(container.settings, container.hardware)


@protected.get("/languages", summary="Languages the speech models understand")
def list_languages() -> list[LanguageView]:
    return [LanguageView(code=code, name=name) for code, name in supported_languages()]


@protected.get("/voices", summary="Stock voices of the speech providers that are usable now")
def list_voices(
    container: AppContainer,
    lang: Annotated[str | None, Query(description="Only voices for this language code")] = None,
) -> list[VoiceView]:
    """Never downloads a model or calls a paid API: a provider that would have to is left out."""
    voices = voices_service.list_voices(container.settings, container.hardware, lang)
    return [
        VoiceView(
            id=v.id, name=v.name or v.id, language=v.language, provider=v.provider, gender=v.gender
        )
        for v in voices
    ]
