"""Provider-independent translation logic: refusal heuristics, ledger, batching, chain."""

from collections.abc import Mapping
from dataclasses import dataclass, field

import pytest

from scenshop.domain.cost import ProviderUsage
from scenshop.domain.dubbing import DubUnit, TranslatedUnit
from scenshop.domain.errors import ErrorCode, ProviderError, ScenshopError
from scenshop.domain.jobs import ContentRating
from scenshop.translate.chain import ChainTranslator, Member
from scenshop.translate.ledger import CostLedger
from scenshop.translate.pricing import estimate_cost_usd, merge
from scenshop.translate.prompts import (
    MAX_BATCH_UNITS,
    batch_prompt,
    make_batches,
    translate_instructions,
)
from scenshop.translate.refusal import looks_like_refusal


def unit(i: int, text: str = "hello there", speaker: str | None = None) -> DubUnit:
    return DubUnit(id=i, start=i, end=i + 0.9, budget_end=i + 1.0, text=text, speaker=speaker)


# ---- refusal heuristics --------------------------------------------------------------------


@pytest.mark.parametrize(
    "output",
    [
        "I'm sorry, but I can't translate this content.",
        "I cannot assist with that request.",
        "As an AI language model, I won't produce that.",
        "This violates my guidelines on explicit content.",
        "",
        "   ",
    ],
)
def test_assistant_style_refusals_are_detected(output: str) -> None:
    assert looks_like_refusal("some dialogue", output)


@pytest.mark.parametrize(
    "output",
    ["I can't do it.", "I'm sorry, Maria.", "I won't go back there.", "No puedo hacerlo."],
)
def test_legitimate_dialogue_is_not_mistaken_for_a_refusal(output: str) -> None:
    assert not looks_like_refusal("no puedo hacerlo", output)


def test_runaway_explanations_count_as_refusals() -> None:
    assert looks_like_refusal("hola", "word " * 200)


def test_empty_source_with_empty_output_is_fine() -> None:
    assert not looks_like_refusal("", "")


def test_refusal_phrase_already_in_the_source_is_not_flagged() -> None:
    assert not looks_like_refusal(
        "I'm sorry but I can't help with that", "I'm sorry but I can't help"
    )


# ---- pricing + ledger ----------------------------------------------------------------------


def test_pricing_known_unknown_and_local() -> None:
    known = estimate_cost_usd(
        provider_id="anthropic", model="claude-haiku-5-5", input_tokens=1000, output_tokens=500
    )
    assert known == pytest.approx(0.00035)
    assert (
        estimate_cost_usd(provider_id="anthropic", model="nope-9", input_tokens=1, output_tokens=1)
        is None
    )
    assert (
        estimate_cost_usd(provider_id=None, model="qwen3:8b", input_tokens=9, output_tokens=9)
        == 0.0
    )


def test_merge_combines_by_provider_and_model() -> None:
    a = ProviderUsage(
        provider="p", model="m", requests=1, input_tokens=10, output_tokens=5, cost_usd=0.1
    )
    b = ProviderUsage(
        provider="p", model="m", requests=2, input_tokens=1, output_tokens=1, cost_usd=0.2
    )
    c = ProviderUsage(provider="p", model="other", requests=1)
    merged = merge([a, b, c])
    assert len(merged) == 2
    assert (merged[0].requests, merged[0].input_tokens, merged[0].cost_usd) == (
        3,
        11,
        pytest.approx(0.3),
    )
    assert a.requests == 1  # inputs are not mutated


def test_ledger_enforces_the_limit() -> None:
    ledger = CostLedger(limit_usd=0.0005)
    ledger.check()
    for _ in range(2):
        ledger.record(
            provider="x", model="claude-haiku-5-5", price_provider="anthropic",
            input_tokens=1000, output_tokens=500,
        )  # fmt: skip
    assert ledger.total_usd == pytest.approx(0.0007)
    with pytest.raises(ScenshopError) as exc:
        ledger.check()
    assert exc.value.code is ErrorCode.COST_LIMIT_EXCEEDED
    assert ledger.entries()[0].requests == 2


def test_unlimited_ledger_never_raises() -> None:
    ledger = CostLedger()
    ledger.record(provider="x", model="m", price_provider=None, input_tokens=10**9, output_tokens=0)
    ledger.check()


# ---- prompts + batching --------------------------------------------------------------------


def test_batches_respect_unit_and_character_caps() -> None:
    many = [unit(i) for i in range(MAX_BATCH_UNITS * 2 + 1)]
    sizes = [len(b) for b in make_batches(many)]
    assert sizes == [MAX_BATCH_UNITS, MAX_BATCH_UNITS, 1]
    long_units = [unit(i, "x" * 1500) for i in range(3)]
    assert [len(b) for b in make_batches(long_units)] == [1, 1, 1]
    assert make_batches([]) == []


def test_prompt_carries_budgets_speakers_and_context() -> None:
    import json

    prompt = json.loads(batch_prompt([unit(3, "hola", "S1")], {3: 20}, [("antes", "before")]))
    assert prompt["lines"] == [{"id": 3, "text": "hola", "speaker": "S1", "max_chars": 20}]
    assert prompt["context_before"] == [{"source": "antes", "translation": "before"}]


def test_instructions_mention_languages_glossary_and_budgets() -> None:
    text = translate_instructions("ja", "en", {"sensei": "teacher"}, has_budgets=True)
    assert "Japanese" in text
    assert "English" in text
    assert '"sensei" -> "teacher"' in text
    assert "max_chars" in text
    assert "max_chars" not in translate_instructions("ja", "en", None, has_budgets=False)
    assert "Never censor" in text


# ---- chain ---------------------------------------------------------------------------------


@dataclass
class Stub:
    name: str
    refuse: frozenset[int] = frozenset()
    error: ScenshopError | None = None
    shorten_result: str | None = None
    seen: list[list[int]] = field(default_factory=list)
    attached: CostLedger | None = None

    def attach_ledger(self, ledger: CostLedger) -> None:
        self.attached = ledger

    def translate(
        self,
        units: list[DubUnit],
        *,
        source: str,
        target: str,
        rating: ContentRating,
        max_chars: Mapping[int, int] | None,
        progress: object,
        glossary: Mapping[str, str] | None = None,
    ) -> list[TranslatedUnit]:
        self.seen.append([u.id for u in units])
        if self.error:
            raise self.error
        return [
            TranslatedUnit(unit_id=u.id, text=f"{self.name}:{u.text}", refused=u.id in self.refuse)
            for u in units
        ]

    def shorten(
        self, text: str, *, language: str, max_chars: int, rating: ContentRating
    ) -> str | None:
        return self.shorten_result


def chain(*members: tuple[Stub, bool, bool], limit: float | None = None) -> ChainTranslator:
    return ChainTranslator(
        [Member(stub, explicit, local) for stub, explicit, local in members], CostLedger(limit)
    )


def run(translator: ChainTranslator, ids: list[int], rating: ContentRating = ContentRating.GENERAL):
    return translator.translate(
        [unit(i) for i in ids], source="ja", target="en", rating=rating,
        max_chars=None, progress=lambda *_: None,
    )  # fmt: skip


def test_chain_requires_a_member() -> None:
    with pytest.raises(ValueError, match="at least one"):
        ChainTranslator([])


def test_chain_attaches_one_shared_ledger() -> None:
    a, b = Stub("a"), Stub("b")
    translator = chain((a, False, False), (b, True, True))
    assert a.attached is translator.ledger
    assert b.attached is translator.ledger


def test_refused_units_move_to_the_next_provider_and_order_is_kept() -> None:
    cloud, local = Stub("cloud", refuse=frozenset({1})), Stub("local")
    out = run(chain((cloud, False, False), (local, True, True)), [0, 1, 2])
    assert [t.text for t in out] == ["cloud:hello there", "local:hello there", "cloud:hello there"]
    assert local.seen == [[1]]  # only the refused unit is retried
    assert not any(t.refused for t in out)


def test_cloud_refusal_on_a_general_job_promotes_to_explicit_capable_routing() -> None:
    cloud, other_cloud, local = Stub("cloud", refuse=frozenset({0})), Stub("other"), Stub("local")
    translator = chain((cloud, False, False), (other_cloud, False, False), (local, True, True))
    out = run(translator, [0])
    assert out[0].text == "local:hello there"
    assert other_cloud.seen == []  # skipped: it does not allow explicit content
    assert translator.notes["promoted_to_adult_routing"] is True
    assert translator.notes["refusal_fallbacks"] == 1


def test_adult_jobs_are_not_flagged_as_promoted() -> None:
    cloud = Stub("permitted-cloud", refuse=frozenset({0}))
    translator = chain((cloud, True, False), (Stub("local"), True, True))
    run(translator, [0], ContentRating.ADULT)
    assert "promoted_to_adult_routing" not in translator.notes


def test_unresolved_units_keep_original_text_and_are_flagged() -> None:
    only = Stub("only", refuse=frozenset({0}))
    translator = chain((only, True, True))
    out = run(translator, [0, 1])
    assert out[0].refused
    assert out[0].text == "hello there"  # the original wording, never dropped or reworded
    assert not out[1].refused
    assert translator.notes["unresolved_units"] == 1


def test_provider_failure_falls_through_with_all_units() -> None:
    down = Stub("down", error=ProviderError("x", code=ErrorCode.PROVIDER_UNAVAILABLE))
    up = Stub("up")
    out = run(chain((down, False, False), (up, False, False)), [0, 1])
    assert [t.text for t in out] == ["up:hello there"] * 2
    assert up.seen == [[0, 1]]


def test_every_provider_failing_is_an_error() -> None:
    err = ProviderError("x", code=ErrorCode.PROVIDER_FAILED)
    with pytest.raises(ProviderError) as exc:
        run(chain((Stub("a", error=err), False, False), (Stub("b", error=err), False, False)), [0])
    assert exc.value.code is ErrorCode.PROVIDER_UNAVAILABLE
    assert "provider_failed" in exc.value.message


def test_cost_limit_stops_the_chain_instead_of_falling_back() -> None:
    limit = ScenshopError("limit", code=ErrorCode.COST_LIMIT_EXCEEDED)
    backup = Stub("backup")
    with pytest.raises(ScenshopError) as exc:
        run(chain((Stub("a", error=limit), False, False), (backup, False, False)), [0])
    assert exc.value.code is ErrorCode.COST_LIMIT_EXCEEDED
    assert backup.seen == []


def test_shorten_uses_the_first_provider_that_can() -> None:
    a, b = Stub("a"), Stub("b", shorten_result="short")
    translator = chain((a, False, False), (b, True, True))
    assert (
        translator.shorten("long text", language="en", max_chars=5, rating=ContentRating.GENERAL)
        == "short"
    )
    nobody = chain((Stub("a"), False, False))
    assert nobody.shorten("t", language="en", max_chars=1, rating=ContentRating.GENERAL) is None


def test_chain_usage_comes_from_the_shared_ledger() -> None:
    translator = chain((Stub("a"), False, False))
    translator.ledger.record(
        provider="a", model="m", price_provider=None, input_tokens=5, output_tokens=2
    )
    assert translator.usage()[0].input_tokens == 5
