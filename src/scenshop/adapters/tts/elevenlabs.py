"""ElevenLabs Flash text-to-speech over httpx.

Cloud provider: never selected for adult jobs unless the operator opted it in (ADR 0006).
Text is sent only to the API request body; it never appears in errors or logs.
"""

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from scenshop.adapters.tts._common import alternate_genders, clean_text, write_pcm16
from scenshop.config.settings import Settings
from scenshop.domain.audio import VoiceInfo
from scenshop.domain.cost import ProviderUsage
from scenshop.domain.dubbing import SynthClip
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import HardwareProfile
from scenshop.domain.language import LanguageCode

BASE_URL = "https://api.elevenlabs.io"
MODEL = "eleven_flash_v2_5"
SAMPLE_RATE = 24000
USD_PER_CHARACTER = 0.00004  # catalog estimate (~$0.04 per 1K); real billing depends on the plan
MAX_ATTEMPTS = 4
_RETRY_STATUS = {429, 500, 502, 503, 504}
# Premade voices exist on every account and speak any language of the multilingual models.
PREMADE: tuple[tuple[str, str, str], ...] = (
    ("EXAVITQu4vr4xnSDxMaL", "Sarah", "female"),
    ("pNInz6obpgDQGcFmaJgB", "Adam", "male"),
    ("21m00Tcm4TlvDq8ikWAM", "Rachel", "female"),
    ("JBFqnCBsd6RMkjVDRZzb", "George", "male"),
)
FLASH_LANGUAGES = frozenset(
    [
        "ar",
        "bg",
        "cs",
        "da",
        "de",
        "el",
        "en",
        "es",
        "fi",
        "fil",
        "fr",
        "hi",
        "hr",
        "hu",
        "id",
        "it",
        "ja",
        "ko",
        "ms",
        "nl",
        "no",
        "pl",
        "pt",
        "ro",
        "ru",
        "sk",
        "sv",
        "ta",
        "tr",
        "uk",
        "vi",
        "zh",
    ]
)


def _plan_blocks_cloning(response: httpx.Response) -> bool:
    """True when the API says the subscription lacks cloning (matched on codes, never echoed)."""
    if response.status_code not in {400, 401, 402}:
        return False
    try:
        detail = response.json()["detail"]
        return bool(detail["status"] == "can_not_use_instant_voice_cloning")
    except (ValueError, KeyError, TypeError):
        return False


class ElevenLabsSynthesizer:
    name = "elevenlabs-tts"

    def __init__(
        self,
        *,
        settings: Settings,
        hardware: HardwareProfile,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        key = settings.secret("elevenlabs_api_key")
        if not key:
            msg = "ELEVENLABS_API_KEY is not set"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
        self._headers = {"xi-api-key": key}
        self._client = client or httpx.Client(
            base_url=BASE_URL, timeout=httpx.Timeout(120.0, connect=15.0)
        )
        self._sleep = sleep
        self._characters = 0
        self._requests = 0

    def voices(self, language: LanguageCode) -> list[VoiceInfo]:
        if language not in FLASH_LANGUAGES:
            return []
        return alternate_genders(
            [VoiceInfo(id=i, language=language, gender=g, name=n) for i, n, g in PREMADE]
        )

    def usage(self) -> list[ProviderUsage]:
        if not self._requests:
            return []
        return [
            ProviderUsage(
                provider=self.name,
                model=MODEL,
                requests=self._requests,
                characters=self._characters,
                cost_usd=round(self._characters * USD_PER_CHARACTER, 6),
            )
        ]

    def synthesize(
        self, text: str, *, voice: str, language: LanguageCode, out_path: Path, unit_id: int
    ) -> SynthClip:
        body = {"text": clean_text(text), "model_id": MODEL, "language_code": language}
        audio = self._post(voice, body)
        self._requests += 1
        self._characters += len(body["text"])
        duration = write_pcm16(out_path, audio, SAMPLE_RATE)
        return SynthClip(
            unit_id=unit_id, path=out_path, duration_s=duration, voice=voice, provider=self.name
        )

    def clone_voice(self, reference: Path, *, name: str) -> str:
        """Instant voice clone from one reference recording (``POST /v1/voices/add``)."""
        try:
            data = reference.read_bytes()
        except OSError as exc:
            msg = "could not read the reference clip"
            raise ProviderError(msg, code=ErrorCode.INTERNAL) from exc
        response = self._send(
            "POST",
            "/v1/voices/add",
            data={"name": name},
            files={"files": (reference.name, data, "audio/wav")},
        )
        if response.status_code == 403:  # e.g. the sample matches a protected library voice
            msg = "elevenlabs refused to clone this voice"
            raise ProviderError(msg, code=ErrorCode.CLONING_NOT_ALLOWED)
        if _plan_blocks_cloning(response):  # a free plan answers HTTP 400, not 403
            msg = "your ElevenLabs plan does not include instant voice cloning"
            raise ProviderError(msg, code=ErrorCode.CLONING_NOT_ALLOWED)
        self._check(response)
        try:
            payload = response.json()
            voice_id = payload["voice_id"]
            verification = bool(payload.get("requires_verification"))
        except (ValueError, KeyError, TypeError) as exc:
            msg = "elevenlabs returned an unexpected clone response"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED) from exc
        if not isinstance(voice_id, str) or not voice_id.isalnum():
            msg = "elevenlabs returned an invalid voice id"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)
        if verification:
            self.delete_voice(voice_id)  # unusable and left behind otherwise
            msg = "elevenlabs requires verification before this voice can be used"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
        return voice_id

    def delete_voice(self, voice_id: str) -> None:
        if not voice_id.isalnum():
            msg = "invalid ElevenLabs voice id"
            raise ProviderError(msg, code=ErrorCode.INVALID_REQUEST)
        response = self._send("DELETE", f"/v1/voices/{voice_id}")
        if response.status_code != 404:  # already gone is fine
            self._check(response)

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        """One request with the same retry policy as synthesis, for the voice endpoints."""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._client.request(method, path, headers=self._headers, **kwargs)
            except httpx.HTTPError as exc:
                if attempt == MAX_ATTEMPTS:
                    msg = f"elevenlabs request failed ({type(exc).__name__})"
                    raise ProviderError(
                        msg, code=ErrorCode.PROVIDER_FAILED, retryable=True
                    ) from exc
                self._sleep(2.0**attempt)
                continue
            if response.status_code in _RETRY_STATUS and attempt < MAX_ATTEMPTS:
                self._sleep(2.0**attempt)
                continue
            return response
        msg = "elevenlabs request failed"  # pragma: no cover - loop always returns or raises
        raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)

    @staticmethod
    def _check(response: httpx.Response) -> None:
        status = response.status_code
        if status in {401, 403}:
            msg = "elevenlabs rejected the API key"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
        if status >= 400:
            msg = f"elevenlabs returned HTTP {status}"
            raise ProviderError(
                msg, code=ErrorCode.PROVIDER_FAILED, retryable=status in _RETRY_STATUS
            )

    def _post(self, voice: str, body: dict[str, str]) -> bytes:
        if not voice.isalnum():  # ids are alphanumeric; keeps odd input out of the URL path
            msg = "invalid ElevenLabs voice id"
            raise ProviderError(msg, code=ErrorCode.INVALID_REQUEST)
        path = f"/v1/text-to-speech/{voice}"
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._client.post(
                    path,
                    params={"output_format": f"pcm_{SAMPLE_RATE}"},
                    headers=self._headers,
                    json=body,
                )
            except httpx.HTTPError as exc:
                if attempt == MAX_ATTEMPTS:
                    msg = f"elevenlabs request failed ({type(exc).__name__})"
                    raise ProviderError(
                        msg, code=ErrorCode.PROVIDER_FAILED, retryable=True
                    ) from exc
                self._sleep(2.0**attempt)
                continue
            if response.status_code in _RETRY_STATUS and attempt < MAX_ATTEMPTS:
                retry_after = response.headers.get("retry-after")
                self._sleep(
                    float(retry_after) if retry_after and retry_after.isdigit() else 2.0**attempt
                )
                continue
            return self._audio(response)
        msg = "elevenlabs request failed"  # pragma: no cover - loop always returns or raises
        raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)

    @staticmethod
    def _audio(response: httpx.Response) -> bytes:
        status = response.status_code
        if status in {401, 403}:
            msg = "elevenlabs rejected the API key"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
        if status == 402:
            msg = "elevenlabs account has no quota left"
            raise ProviderError(msg, code=ErrorCode.COST_LIMIT_EXCEEDED)
        if status >= 400:  # never include the body: it can quote the submitted text
            msg = f"elevenlabs returned HTTP {status}"
            raise ProviderError(
                msg, code=ErrorCode.PROVIDER_FAILED, retryable=status in _RETRY_STATUS
            )
        if not response.content or len(response.content) % 2:
            msg = "elevenlabs returned malformed audio"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)
        return response.content
