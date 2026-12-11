"""Groq-hosted Whisper (whisper-large-v3-turbo): the cheapest cloud transcription.

Cloud provider: never selected for adult jobs unless the operator opted it in (ADR 0006).
"""

import math
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from scenshop.adapters.stt._common import (
    detection_from_probs,
    get,
    make_segment,
    make_word,
)
from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import HardwareProfile
from scenshop.domain.language import LanguageCode, LanguageDetection, language_from_name
from scenshop.domain.transcript import Segment, Transcript
from scenshop.ports.speech import ProgressFn
from scenshop.speech.windows import split_wav

BASE_URL = "https://api.groq.com/openai/v1"
MODEL = "whisper-large-v3-turbo"
CHUNK_S = 600.0  # 10 min of 16 kHz mono PCM is ~19 MB, under the 25 MB upload limit
MAX_ATTEMPTS = 4
_RETRY_STATUS = {429, 500, 502, 503, 504}


class GroqWhisperStt:
    name = "groq-whisper"

    def __init__(
        self,
        *,
        settings: Settings,
        hardware: HardwareProfile,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        work_dir: Path | None = None,
    ) -> None:
        key = settings.secret("groq_api_key")
        if not key:
            msg = "GROQ_API_KEY is not set"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
        self._headers = {"Authorization": f"Bearer {key}"}
        self._client = client or httpx.Client(
            base_url=BASE_URL, timeout=httpx.Timeout(180.0, connect=15.0)
        )
        self._sleep = sleep
        self._work = work_dir or settings.data_dir / "tmp" / "groq"

    def _post(self, audio: Path, language: str | None) -> dict[str, Any]:
        data: dict[str, str | list[str]] = {
            "model": MODEL,
            "response_format": "verbose_json",
            "temperature": "0",
            "timestamp_granularities[]": ["segment", "word"],
        }
        if language:
            data["language"] = language
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                with audio.open("rb") as fh:
                    response = self._client.post(
                        "/audio/transcriptions",
                        headers=self._headers,
                        data=data,
                        files={"file": (audio.name, fh, "audio/wav")},
                    )
            except httpx.HTTPError as exc:
                if attempt == MAX_ATTEMPTS:
                    msg = f"groq request failed ({type(exc).__name__})"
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
            return self._parse(response)
        msg = "groq request failed"  # pragma: no cover - loop always returns or raises
        raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)

    @staticmethod
    def _parse(response: httpx.Response) -> dict[str, Any]:
        status = response.status_code
        if status in {401, 403}:
            msg = "groq rejected the API key"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
        if status >= 400:
            msg = f"groq returned HTTP {status}"
            raise ProviderError(
                msg, code=ErrorCode.PROVIDER_FAILED, retryable=status in _RETRY_STATUS
            )
        try:
            body = response.json()
        except ValueError as exc:
            msg = "groq returned a malformed response"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED) from exc
        if not isinstance(body, dict):
            msg = "groq returned an unexpected response"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)
        return body

    def detect_language(self, audio: Path) -> LanguageDetection:
        """The API reports the language but no probability, so confidence is estimated from
        the decoding likelihood: ``0.5 + 0.5 * exp(mean avg_logprob)`` (0.2 if nothing decoded).
        """
        body = self._post(audio, None)
        code = language_from_name(str(body.get("language", "")))
        if code is None:
            msg = "groq did not report a language"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)
        logprobs = [float(s["avg_logprob"]) for s in body.get("segments", []) if "avg_logprob" in s]
        confidence = 0.5 + 0.5 * math.exp(sum(logprobs) / len(logprobs)) if logprobs else 0.2
        return detection_from_probs(
            [(code, min(confidence, 0.99))],
            provider=self.name,
            speech_seconds=float(body.get("duration", 0.0) or 0.0),
            normalize=language_from_name,
        )

    def transcribe(
        self, audio: Path, language: LanguageCode | None, progress: ProgressFn
    ) -> Transcript:
        chunks = split_wav(audio, CHUNK_S, self._work / audio.stem)
        segments: list[Segment] = []
        detected: str | None = None
        for n, (offset, path) in enumerate(chunks):
            body = self._post(path, language)
            detected = detected or language_from_name(str(body.get("language", "")))
            segments.extend(self._segments(body, offset, start_index=len(segments)))
            progress((n + 1) / len(chunks), None)
        return Transcript(
            language=language or detected or "en", segments=segments, provider=self.name
        )

    @staticmethod
    def _segments(body: dict[str, Any], offset: float, start_index: int) -> list[Segment]:
        words = [
            (
                float(get(w, "start", 0.0)) + offset,
                float(get(w, "end", 0.0)) + offset,
                str(get(w, "word", "")),
            )
            for w in body.get("words", [])
        ]
        out: list[Segment] = []
        for seg in body.get("segments", []):
            start, end = float(seg["start"]) + offset, float(seg["end"]) + offset
            seg_words = [
                make_word(text, ws, we, None)
                for ws, we, text in words
                if start - 0.05 <= ws < end + 0.05
            ]
            out.append(
                make_segment(
                    start_index + len(out),
                    start,
                    end,
                    str(seg.get("text", "")),
                    seg_words,
                    avg_logprob=seg.get("avg_logprob"),
                    no_speech_prob=seg.get("no_speech_prob"),
                    compression_ratio=seg.get("compression_ratio"),
                )
            )
        return out
