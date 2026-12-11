"""LLM translator backends against scripted models (no network, no API keys)."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from pydantic_ai import ModelMessage, ModelResponse, TextPart, ToolCallPart, UserPromptPart
from pydantic_ai.exceptions import ContentFilterError, ModelHTTPError
from pydantic_ai.models.function import AgentInfo, FunctionModel

from scenshop.adapters.translate import factories
from scenshop.adapters.translate.openai_compat import ChatCompletionsTranslator, extract_json
from scenshop.adapters.translate.pydantic_ai import PydanticAiTranslator
from scenshop.config.settings import Settings
from scenshop.domain.dubbing import DubUnit
from scenshop.domain.errors import ErrorCode, ProviderError, ScenshopError
from scenshop.domain.hardware import Accelerator, FfmpegCapabilities, HardwareProfile
from scenshop.domain.jobs import ContentRating
from scenshop.translate.ledger import CostLedger

GENERAL = ContentRating.GENERAL


def unit(i: int, text: str) -> DubUnit:
    return DubUnit(id=i, start=i, end=i + 0.9, budget_end=i + 1.0, text=text)


def lines_of(messages: list[ModelMessage]) -> list[dict[str, Any]]:
    for message in messages:  # the original request, even on a validation retry
        for part in message.parts:
            if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                return json.loads(part.content)["lines"]  # type: ignore[no-any-return]
    raise AssertionError("no user prompt")


def tool_reply(info: AgentInfo, items: list[dict[str, Any]]) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"items": items})])


def pai(fn: Callable[[list[ModelMessage], AgentInfo], ModelResponse]) -> PydanticAiTranslator:
    return PydanticAiTranslator(
        name="stub-cloud",
        model=FunctionModel(fn),
        model_name="claude-haiku-5-5",
        price_provider="anthropic",
    )


def translate(t: Any, units: list[DubUnit], **kw: Any) -> list[Any]:
    return t.translate(
        units, source="ja", target="en", rating=GENERAL, max_chars=kw.get("max_chars"),
        progress=lambda *_: None, glossary=kw.get("glossary"),
    )  # fmt: skip


# ---- Pydantic AI backend -------------------------------------------------------------------


def test_pydantic_ai_translates_in_order_and_records_usage() -> None:
    seen: dict[str, Any] = {}

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen["instructions"] = info.instructions
        return tool_reply(
            info, [{"id": ln["id"], "text": f"EN {ln['text']}"} for ln in lines_of(messages)]
        )

    translator = pai(fn)
    out = translate(
        translator, [unit(0, "konnichiwa"), unit(1, "genki?")], glossary={"genki": "well"}
    )
    assert [t.text for t in out] == ["EN konnichiwa", "EN genki?"]
    assert not any(t.refused for t in out)
    assert '"genki" -> "well"' in seen["instructions"]
    usage = translator.usage()
    assert usage[0].requests == 1
    assert usage[0].input_tokens > 0
    assert usage[0].cost_usd is not None


def test_budgets_are_forwarded_and_recorded() -> None:
    budgets: list[Any] = []

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        budgets.extend(ln.get("max_chars") for ln in lines_of(messages))
        return tool_reply(info, [{"id": ln["id"], "text": "ok"} for ln in lines_of(messages)])

    out = translate(pai(fn), [unit(0, "a"), unit(1, "b")], max_chars={0: 12, 1: 30})
    assert budgets == [12, 30]
    assert [t.max_chars for t in out] == [12, 30]


def test_missing_ids_trigger_a_validated_retry() -> None:
    calls = 0

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal calls
        calls += 1
        ids = [ln["id"] for ln in lines_of(messages)]
        items = (
            [{"id": ids[0], "text": "one"}]
            if calls == 1
            else [{"id": i, "text": str(i)} for i in ids]
        )
        return tool_reply(info, items)

    out = translate(pai(fn), [unit(0, "a"), unit(1, "b")])
    assert calls == 2
    assert [t.text for t in out] == ["0", "1"]


def test_model_declared_refusals_are_flagged_with_original_text() -> None:
    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return tool_reply(
            info,
            [
                {"id": ln["id"], "text": "", "refused": ln["id"] == 1}
                | ({"text": "fine"} if ln["id"] != 1 else {})
                for ln in lines_of(messages)
            ],
        )

    out = translate(pai(fn), [unit(0, "a"), unit(1, "secret words")])
    assert [t.refused for t in out] == [False, True]
    assert out[1].text == "secret words"


def test_refusal_looking_text_is_flagged_even_without_the_flag() -> None:
    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return tool_reply(
            info,
            [
                {"id": ln["id"], "text": "I'm sorry, but I can't translate this."}
                for ln in lines_of(messages)
            ],
        )

    assert translate(pai(fn), [unit(0, "x")])[0].refused


def test_content_filter_isolates_only_the_blocked_line() -> None:
    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        lines = lines_of(messages)
        if any("BLOCKED" in ln["text"] for ln in lines):
            raise ContentFilterError("filtered")
        return tool_reply(info, [{"id": ln["id"], "text": f"ok {ln['id']}"} for ln in lines])

    out = translate(pai(fn), [unit(0, "fine"), unit(1, "BLOCKED line"), unit(2, "also fine")])
    assert [t.refused for t in out] == [False, True, False]
    assert out[0].text == "ok 0"
    assert out[1].text == "BLOCKED line"


def test_http_400_is_treated_as_a_content_rejection() -> None:
    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raise ModelHTTPError(400, "m", body={"error": "policy"})

    assert translate(pai(fn), [unit(0, "x")])[0].refused


@pytest.mark.parametrize(
    ("status", "code"), [(401, ErrorCode.PROVIDER_UNAVAILABLE), (503, ErrorCode.PROVIDER_FAILED)]
)
def test_http_errors_map_to_provider_errors_without_leaking_bodies(
    status: int, code: ErrorCode
) -> None:
    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raise ModelHTTPError(status, "m", body={"echo": "private dialogue"})

    with pytest.raises(ProviderError) as exc:
        translate(pai(fn), [unit(0, "private dialogue")])
    assert exc.value.code is code
    assert "private" not in exc.value.message


def test_unusable_answers_for_a_single_line_fail_the_provider() -> None:
    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[TextPart("no tool call here")])

    with pytest.raises(ProviderError) as exc:
        translate(pai(fn), [unit(0, "x")])
    assert exc.value.code is ErrorCode.PROVIDER_FAILED


def test_cost_limit_stops_between_batches() -> None:
    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return tool_reply(info, [{"id": ln["id"], "text": "y"} for ln in lines_of(messages)])

    translator = pai(fn)
    translator.attach_ledger(CostLedger(limit_usd=0.0))
    with pytest.raises(ScenshopError) as exc:
        translate(translator, [unit(0, "x")])
    assert exc.value.code is ErrorCode.COST_LIMIT_EXCEEDED


def test_many_units_are_split_into_batches_with_context() -> None:
    contexts: list[Any] = []

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        part = next(p for p in messages[-1].parts if isinstance(p, UserPromptPart))
        contexts.append(json.loads(str(part.content)).get("context_before"))
        return tool_reply(
            info, [{"id": ln["id"], "text": f"t{ln['id']}"} for ln in lines_of(messages)]
        )

    out = translate(pai(fn), [unit(i, f"line {i}") for i in range(30)])
    assert [t.text for t in out] == [f"t{i}" for i in range(30)]
    assert contexts[0] is None
    assert contexts[1] == [{"source": f"line {i}", "translation": f"t{i}"} for i in (9, 10, 11)]


def test_shorten_returns_a_shorter_line_or_none() -> None:
    def make(text: str, refused: bool = False) -> PydanticAiTranslator:
        def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            return ModelResponse(
                parts=[ToolCallPart(info.output_tools[0].name, {"text": text, "refused": refused})]
            )

        return pai(fn)

    args: dict[str, Any] = {"language": "en", "max_chars": 10, "rating": GENERAL}
    assert make("short one").shorten("a much longer sentence", **args) == "short one"
    assert make("a much longer sentence indeed").shorten("a much longer sentence", **args) is None
    assert make("", refused=True).shorten("a much longer sentence", **args) is None


# ---- OpenAI-compatible backend -------------------------------------------------------------


def compat(
    handler: Callable[[httpx.Request], httpx.Response], sleeps: list[float] | None = None, **kw: Any
) -> ChatCompletionsTranslator:
    return ChatCompletionsTranslator(
        name="stub-local", model_name="qwen3:8b", price_provider=None,
        client=httpx.Client(base_url="http://llm.test/v1", transport=httpx.MockTransport(handler)),
        sleep=(sleeps.append if sleeps is not None else lambda _s: None), **kw,
    )  # fmt: skip


def completion(content: str, *, finish: str = "stop", **extra: Any) -> httpx.Response:
    message = {"role": "assistant", "content": content} | extra
    return httpx.Response(
        200,
        json={
            "choices": [{"message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 8},
        },
    )


def request_lines(request: httpx.Request) -> list[dict[str, Any]]:
    body = json.loads(request.content)
    return json.loads(body["messages"][1]["content"])["lines"]  # type: ignore[no-any-return]


def test_extract_json_strips_reasoning_and_prose() -> None:
    assert extract_json('<think>hmm {x}</think> Sure!\n{"items": []}\nDone') == '{"items": []}'
    assert extract_json("no json") == "no json"


def test_compat_translates_and_sends_the_right_request() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        items = [{"id": ln["id"], "text": f"EN {ln['text']}"} for ln in request_lines(request)]
        return completion(json.dumps({"items": items}))

    translator = compat(handler)
    out = translate(translator, [unit(0, "hola"), unit(1, "adios")])
    assert [t.text for t in out] == ["EN hola", "EN adios"]
    body = seen[0]
    assert body["model"] == "qwen3:8b"
    assert body["response_format"] == {"type": "json_object"}
    assert body["temperature"] == 0.2
    assert "max_tokens" in body
    assert "JSON" in body["messages"][0]["content"]
    usage = translator.usage()[0]
    assert (usage.input_tokens, usage.output_tokens, usage.cost_usd) == (20, 8, 0.0)


def test_compat_openai_parameter_names_and_auth_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        items = [{"id": ln["id"], "text": "x"} for ln in request_lines(request)]
        return completion(json.dumps({"items": items}))

    translator = compat(
        handler, api_key="sk-test", max_tokens_param="max_completion_tokens", send_temperature=False
    )
    translate(translator, [unit(0, "a")])
    body = json.loads(seen[0].content)
    assert "max_completion_tokens" in body
    assert "max_tokens" not in body
    assert "temperature" not in body
    assert seen[0].headers["authorization"] == "Bearer sk-test"


def test_compat_corrects_malformed_answers_then_succeeds() -> None:
    replies = iter(["not json at all", '{"items": [{"id": 5, "text": "wrong id"}]}'])
    prompts: list[list[dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        prompts.append(body["messages"])
        try:
            return completion(next(replies))
        except StopIteration:
            ids = [ln["id"] for ln in request_lines(request)]
            return completion(json.dumps({"items": [{"id": i, "text": "fixed"} for i in ids]}))

    out = translate(compat(handler), [unit(0, "a")])
    assert out[0].text == "fixed"
    assert len(prompts[-1]) == 6  # system, user, then two assistant/corrective exchanges


def test_compat_gives_up_after_repeated_garbage() -> None:
    with pytest.raises(ProviderError) as exc:
        translate(compat(lambda r: completion("garbage")), [unit(0, "a")])
    assert exc.value.code is ErrorCode.PROVIDER_FAILED


def test_compat_content_filter_and_refusal_field_mark_lines_refused() -> None:
    assert translate(compat(lambda r: completion("", finish="content_filter")), [unit(0, "x")])[
        0
    ].refused
    assert translate(compat(lambda r: completion("", refusal="no")), [unit(0, "x")])[0].refused
    assert translate(compat(lambda r: httpx.Response(400, json={})), [unit(0, "x")])[0].refused


def test_compat_batch_rejection_isolates_the_offending_line() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        lines = request_lines(request)
        if any("BLOCKED" in ln["text"] for ln in lines):
            return completion("", finish="content_filter")
        return completion(json.dumps({"items": [{"id": ln["id"], "text": "ok"} for ln in lines]}))

    out = translate(compat(handler), [unit(0, "fine"), unit(1, "BLOCKED")])
    assert [t.refused for t in out] == [False, True]


def test_compat_retries_transient_errors_then_gives_up_cleanly() -> None:
    attempts = iter([503, 429])
    sleeps: list[float] = []

    def flaky(request: httpx.Request) -> httpx.Response:
        status = next(attempts, 200)
        if status != 200:
            return httpx.Response(status, text="private body")
        return completion(json.dumps({"items": [{"id": 0, "text": "ok"}]}))

    assert translate(compat(flaky, sleeps), [unit(0, "a")])[0].text == "ok"
    assert sleeps == [2.0, 4.0]

    with pytest.raises(ProviderError) as exc:
        translate(compat(lambda r: httpx.Response(500, text="private body")), [unit(0, "a")])
    assert exc.value.retryable
    assert "private" not in exc.value.message


def test_compat_unreachable_server_and_bad_credentials() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderError) as exc:
        translate(compat(down), [unit(0, "a")])
    assert exc.value.code is ErrorCode.PROVIDER_UNAVAILABLE
    with pytest.raises(ProviderError) as unauth:
        translate(compat(lambda r: httpx.Response(401, json={})), [unit(0, "a")])
    assert unauth.value.code is ErrorCode.PROVIDER_UNAVAILABLE


def test_compat_shorten() -> None:
    def make(payload: dict[str, Any]) -> ChatCompletionsTranslator:
        return compat(lambda r: completion(json.dumps(payload)))

    args: dict[str, Any] = {"language": "en", "max_chars": 8, "rating": GENERAL}
    assert make({"text": "tiny", "refused": False}).shorten("a very long line", **args) == "tiny"
    assert make({"text": "", "refused": True}).shorten("a very long line", **args) is None
    assert make({"nonsense": 1}).shorten("a very long line", **args) is None


# ---- factories -----------------------------------------------------------------------------

HW = HardwareProfile(
    system="X", machine="y", cpu_count=1, accelerators=[Accelerator.CPU],
    ffmpeg=FfmpegCapabilities(path="/f", ffprobe_path="/p"),
)  # fmt: skip


def keyed(tmp_path: Any, *, anthropic: str = "", google: str = "", openai: str = "") -> Settings:
    return Settings(
        data_dir=tmp_path,
        anthropic_api_key=SecretStr(anthropic) if anthropic else None,
        google_api_key=SecretStr(google) if google else None,
        openai_api_key=SecretStr(openai) if openai else None,
    )


def test_factories_build_translators_with_the_expected_names(tmp_path: Any) -> None:
    s = keyed(tmp_path, anthropic="a", google="g", openai="o")
    built = {
        "anthropic-haiku": factories.anthropic_haiku(settings=s, hardware=HW),
        "gemini-flash": factories.gemini_flash(settings=s, hardware=HW),
        "openai-mini": factories.openai_mini(settings=s, hardware=HW),
        "ollama": factories.ollama(settings=s, hardware=HW),
    }
    assert {k: v.name for k, v in built.items()} == {k: k for k in built}


@pytest.mark.parametrize("factory", ["anthropic_haiku", "gemini_flash", "openai_mini"])
def test_cloud_factories_need_a_key(
    factory: str, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(ProviderError) as exc:
        getattr(factories, factory)(settings=Settings(data_dir=tmp_path), hardware=HW)
    assert exc.value.code is ErrorCode.PROVIDER_UNAVAILABLE


def test_openai_base_url_is_configurable(tmp_path: Any) -> None:
    s = Settings(
        data_dir=tmp_path, openai_api_key=SecretStr("k"), openai_base_url="https://gateway.test/v1"
    )
    translator = factories.openai_mini(settings=s, hardware=HW)
    assert str(translator._client.base_url).rstrip("/") == "https://gateway.test/v1"


# ---- MADLAD-400 ----------------------------------------------------------------------------


class FakeTokenizer:
    def encode(self, text: str, out_type: type = str) -> list[str]:
        return text.split()

    def decode(self, tokens: list[str]) -> str:
        return " ".join(tokens)


class FakeCt2:
    def __init__(self) -> None:
        self.calls: list[list[list[str]]] = []

    def translate_batch(self, batch: list[list[str]], **_: Any) -> list[Any]:
        from types import SimpleNamespace

        self.calls.append(batch)
        return [
            SimpleNamespace(hypotheses=[["EN:", *tokens[1:]] if tokens[1:] else []])
            for tokens in batch
        ]


def madlad(tmp_path: Any, ct2: FakeCt2 | None = None) -> Any:
    from scenshop.adapters.translate.madlad import MadladTranslator

    return MadladTranslator(
        settings=Settings(data_dir=tmp_path),
        hardware=HW,
        translator=ct2 or FakeCt2(),
        tokenizer=FakeTokenizer(),
    )


def test_madlad_prefixes_the_target_tag_batches_and_never_drops_lines(tmp_path: Any) -> None:
    ct2 = FakeCt2()
    translator = madlad(tmp_path, ct2)
    units = [unit(i, f"hola {i}") for i in range(20)] + [unit(20, "")]
    out = translate(translator, units, max_chars={0: 9})
    assert [len(c) for c in ct2.calls] == [16, 5]  # batched in 16s
    assert ct2.calls[0][0][0] == "<2en>"
    assert out[0].text == "EN: hola 0"
    assert out[0].max_chars == 9
    assert out[20].refused  # an empty hypothesis is flagged; the original wording is kept
    assert out[20].text == ""
    assert not any(t.refused for t in out[:20])


def test_madlad_cannot_shorten_and_needs_configuration(tmp_path: Any) -> None:
    from scenshop.adapters.translate.madlad import MadladTranslator

    assert madlad(tmp_path).shorten("x", language="en", max_chars=1, rating=GENERAL) is None
    with pytest.raises(ProviderError) as exc:
        MadladTranslator(settings=Settings(data_dir=tmp_path), hardware=HW)
    assert exc.value.code is ErrorCode.PROVIDER_UNAVAILABLE
    assert "SCENSHOP_MADLAD_MODEL_DIR" in exc.value.message


def test_madlad_rejects_a_directory_without_a_ctranslate2_model(tmp_path: Any) -> None:
    from scenshop.adapters.translate.madlad import MadladTranslator

    empty = tmp_path / "m"
    empty.mkdir()
    t = MadladTranslator(settings=Settings(data_dir=tmp_path, madlad_model_dir=empty), hardware=HW)
    with pytest.raises(ProviderError) as exc:
        translate(t, [unit(0, "hola")])
    assert "model.bin" in exc.value.message


def test_madlad_wraps_backend_errors_without_content(tmp_path: Any) -> None:
    class Boom(FakeCt2):
        def translate_batch(self, batch: list[list[str]], **_: Any) -> list[Any]:
            raise RuntimeError("private words")

    with pytest.raises(ProviderError) as exc:
        translate(madlad(tmp_path, Boom()), [unit(0, "hola")])
    assert "private" not in exc.value.message


def test_madlad_is_registered_as_an_entry_point() -> None:
    from scenshop.services.registry import load_provider

    assert callable(load_provider("madlad400"))
