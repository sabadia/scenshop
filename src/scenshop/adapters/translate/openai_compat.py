"""OpenAI-compatible chat-completions backend (OpenAI, Ollama, LM Studio, vLLM) over httpx.

Used instead of the ``openai`` SDK to keep the base install light. JSON mode is requested and
the reply is validated here; malformed answers get up to two corrective follow-ups.
"""

import json
import re
import time
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import ValidationError

from scenshop.adapters.translate.base import (
    Batch,
    Completion,
    LlmTranslatorBase,
    Malformed,
    Rejected,
    Short,
    ShortCompletion,
)
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.translate.ledger import CostLedger

_RETRY_STATUS = {429, 500, 502, 503, 504}
_MAX_HTTP_ATTEMPTS = 3
_MAX_FORMAT_ATTEMPTS = 3
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)

BATCH_FORMAT = (
    'Respond with ONLY a JSON object: {"items": [{"id": <int>, "text": "<translation>", '
    '"refused": false}]} containing every id exactly once.'
)
SHORT_FORMAT = 'Respond with ONLY a JSON object: {"text": "<rewritten line>", "refused": false}.'


def extract_json(content: str) -> str:
    """Strip reasoning blocks and surrounding prose; return the outermost JSON object."""
    content = _THINK.sub("", content)
    start, end = content.find("{"), content.rfind("}")
    return content[start : end + 1] if 0 <= start < end else content


class ChatCompletionsTranslator(LlmTranslatorBase):
    def __init__(
        self,
        *,
        name: str,
        model_name: str,
        price_provider: str | None,
        client: httpx.Client,
        api_key: str | None = None,
        max_tokens_param: str = "max_tokens",
        send_temperature: bool = True,
        ledger: CostLedger | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(
            name=name, model_name=model_name, price_provider=price_provider, ledger=ledger
        )
        self._client = client
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._max_tokens_param = max_tokens_param
        self._send_temperature = send_temperature
        self._sleep = sleep

    # ---- transport -------------------------------------------------------------------------------
    def _chat(self, messages: list[dict[str, str]], max_tokens: int) -> tuple[str, int, int]:
        body: dict[str, Any] = {
            "model": self._model_name,
            "messages": messages,
            "response_format": {"type": "json_object"},
            self._max_tokens_param: max_tokens,
        }
        if self._send_temperature:
            body["temperature"] = 0.2
        response = self._post(body)
        try:
            data = response.json()
            choice = data["choices"][0]
            message = choice["message"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise Malformed from None
        if choice.get("finish_reason") == "content_filter" or message.get("refusal"):
            raise Rejected
        usage = data.get("usage") or {}
        return (
            str(message.get("content") or ""),
            int(usage.get("prompt_tokens") or 0),
            int(usage.get("completion_tokens") or 0),
        )

    def _post(self, body: dict[str, Any]) -> httpx.Response:
        for attempt in range(1, _MAX_HTTP_ATTEMPTS + 1):
            try:
                response = self._client.post("/chat/completions", json=body, headers=self._headers)
            except httpx.HTTPError as exc:
                if attempt == _MAX_HTTP_ATTEMPTS:
                    msg = f"{self.name} is unreachable ({type(exc).__name__})"
                    raise ProviderError(
                        msg, code=ErrorCode.PROVIDER_UNAVAILABLE, retryable=True
                    ) from None
                self._sleep(2.0**attempt)
                continue
            status = response.status_code
            if status in _RETRY_STATUS and attempt < _MAX_HTTP_ATTEMPTS:
                self._sleep(2.0**attempt)
                continue
            if status in {401, 403}:
                msg = f"{self.name} rejected the credentials (HTTP {status})"
                raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
            if status == 400:
                raise Rejected
            if status >= 400:
                msg = f"{self.name} returned HTTP {status}"
                raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED, retryable=True)
            return response
        raise Malformed  # pragma: no cover - the loop always returns or raises

    # ---- hooks -----------------------------------------------------------------------------------
    def _complete_batch(
        self, prompt: str, instructions: str, ids: frozenset[int], max_tokens: int
    ) -> Completion:
        messages = [
            {"role": "system", "content": f"{instructions}\n{BATCH_FORMAT}"},
            {"role": "user", "content": prompt},
        ]
        tokens_in = tokens_out = 0
        for _ in range(_MAX_FORMAT_ATTEMPTS):
            content, t_in, t_out = self._chat(messages, max_tokens)
            tokens_in, tokens_out = tokens_in + t_in, tokens_out + t_out
            try:
                batch = Batch.model_validate_json(extract_json(content))
                got = [i.id for i in batch.items]
                if set(got) == ids and len(got) == len(ids):
                    return batch.items, tokens_in, tokens_out
                problem = f"Missing ids: {sorted(ids - set(got))}; fix and return all ids once."
            except ValidationError:
                problem = "That was not valid JSON in the required shape. Reply with the JSON only."
            messages += [
                {"role": "assistant", "content": content},
                {"role": "user", "content": problem},
            ]
        raise Malformed

    def _complete_short(self, text: str, instructions: str) -> ShortCompletion:
        messages = [
            {"role": "system", "content": f"{instructions}\n{SHORT_FORMAT}"},
            {"role": "user", "content": json.dumps({"text": text}, ensure_ascii=False)},
        ]
        content, tokens_in, tokens_out = self._chat(messages, 1024)
        try:
            return Short.model_validate_json(extract_json(content)), tokens_in, tokens_out
        except ValidationError:
            raise Malformed from None
