"""The voices a client can pick, from the speech providers that are usable right now.

Listing must be cheap and side-effect free: it never downloads a model and never calls a paid API.
A provider that cannot answer without doing either is left out, not loaded.
"""

import logging
import shutil

from scenshop.config.settings import Settings
from scenshop.domain.audio import VoiceInfo
from scenshop.domain.hardware import HardwareProfile
from scenshop.domain.jobs import ContentRating
from scenshop.domain.providers import CATALOG, ProviderKind
from scenshop.hardware.selection import Context, availability_problems, module_exists
from scenshop.ports.models import ModelManaged
from scenshop.services.registry import load_provider

log = logging.getLogger(__name__)


class ListedVoice(VoiceInfo):
    provider: str


def _languages(info_languages: frozenset[str] | None, wanted: str | None) -> list[str]:
    if wanted is not None:
        return [wanted]
    return sorted(info_languages) if info_languages else []


def list_voices(
    settings: Settings, hardware: HardwareProfile, language: str | None = None
) -> list[ListedVoice]:
    """Stock voices of every available text-to-speech provider, optionally for one language."""
    if settings.fake_providers:
        return _from_fakes(settings, hardware, language)
    ctx = Context(
        hw=hardware,
        settings=settings,
        profile=settings.profile,
        rating=ContentRating.GENERAL,
        has_module=module_exists,
        has_rubberband_cli=shutil.which("rubberband") is not None,
    )
    found: list[ListedVoice] = []
    for info in CATALOG:
        if info.kind is not ProviderKind.TTS or availability_problems(info, ctx):
            continue
        try:
            synth = load_provider(info.name)(settings=settings, hardware=hardware)
            if isinstance(synth, ModelManaged) and not all(m.installed for m in synth.models()):
                continue  # listing voices would have to download the model
            lister = getattr(synth, "voices", None)
            if lister is None:
                continue
            for lang in _languages(info.languages, language):
                found += [ListedVoice(provider=info.name, **v.model_dump()) for v in lister(lang)]
        except Exception:  # one broken provider must not hide the others
            log.debug("no voices from %s", info.name, exc_info=False)
    return found


def _from_fakes(
    settings: Settings, hardware: HardwareProfile, language: str | None
) -> list[ListedVoice]:
    synth = load_provider("fake-providers")(separation=False).synthesizer
    langs = [language] if language else ["en"]
    return [
        ListedVoice(provider="fake", **v.model_dump()) for lang in langs for v in synth.voices(lang)
    ]
