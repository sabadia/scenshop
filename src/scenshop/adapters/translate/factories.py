"""Entry-point factories for the LLM translators (one per catalog name)."""

import httpx

from scenshop.adapters.translate.openai_compat import ChatCompletionsTranslator
from scenshop.adapters.translate.pydantic_ai import PydanticAiTranslator
from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import HardwareProfile

ANTHROPIC_MODEL = "claude-haiku-5-5"
GOOGLE_MODEL = "gemini-flash-lite-latest"
OPENAI_MODEL = "gpt-5-mini"
OPENAI_BASE_URL = "https://api.openai.com/v1"
_TIMEOUT = httpx.Timeout(300.0, connect=10.0)


def _key(settings: Settings, field: str, env: str) -> str:
    key = settings.secret(field)
    if not key:
        msg = f"{env} is not set"
        raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
    return key


def anthropic_haiku(*, settings: Settings, hardware: HardwareProfile) -> PydanticAiTranslator:
    from pydantic_ai.models.anthropic import AnthropicModel
    from pydantic_ai.providers.anthropic import AnthropicProvider

    name = settings.anthropic_model or ANTHROPIC_MODEL
    key = _key(settings, "anthropic_api_key", "ANTHROPIC_API_KEY")
    model = AnthropicModel(name, provider=AnthropicProvider(api_key=key))
    return PydanticAiTranslator(
        name="anthropic-haiku", model=model, model_name=name, price_provider="anthropic"
    )


def gemini_flash(*, settings: Settings, hardware: HardwareProfile) -> PydanticAiTranslator:
    from pydantic_ai.models.google import GoogleModel
    from pydantic_ai.providers.google import GoogleProvider

    name = settings.google_model or GOOGLE_MODEL
    key = _key(settings, "google_api_key", "GOOGLE_API_KEY")
    model = GoogleModel(name, provider=GoogleProvider(api_key=key))
    return PydanticAiTranslator(
        name="gemini-flash", model=model, model_name=name, price_provider="google"
    )


def openai_mini(*, settings: Settings, hardware: HardwareProfile) -> ChatCompletionsTranslator:
    key = _key(settings, "openai_api_key", "OPENAI_API_KEY")
    return ChatCompletionsTranslator(
        name="openai-mini",
        model_name=settings.openai_model or OPENAI_MODEL,
        price_provider="openai",
        client=httpx.Client(base_url=OPENAI_BASE_URL, timeout=_TIMEOUT),
        api_key=key,
        max_tokens_param="max_completion_tokens",
        send_temperature=False,  # reasoning-style models only accept the default
    )


def ollama(*, settings: Settings, hardware: HardwareProfile) -> ChatCompletionsTranslator:
    return ChatCompletionsTranslator(
        name="ollama",
        model_name=settings.ollama_model,
        price_provider=None,  # local: free
        client=httpx.Client(base_url=settings.ollama_base_url, timeout=_TIMEOUT),
    )
