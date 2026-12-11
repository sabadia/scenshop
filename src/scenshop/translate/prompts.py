"""Prompt construction for LLM translators (pure; content only ever goes into the request)."""

import json
from collections.abc import Mapping, Sequence

from scenshop.domain.dubbing import DubUnit
from scenshop.domain.language import LanguageCode, language_name

MAX_BATCH_UNITS = 12
MAX_BATCH_CHARS = 2500
CONTEXT_LINES = 3


def translate_instructions(
    source: LanguageCode,
    target: LanguageCode,
    glossary: Mapping[str, str] | None,
    *,
    has_budgets: bool,
) -> str:
    rules = [
        f"You are a professional audiovisual translator working from {language_name(source)} "
        f"into {language_name(target)} for dubbing and subtitles.",
        "Translate every line faithfully: keep meaning, register, tone, slang and profanity. "
        "Never censor, soften, moralise, summarise or add notes or explanations.",
        "Each line is one spoken utterance. Write natural spoken language, not literal text.",
        "Keep proper names. Use the neighbouring lines in `context_before` only for continuity.",
        "Return every `id` exactly once, in the same order, with only the translated text.",
        "If you truly cannot translate a line, set refused=true and text to an empty string. "
        "Never replace it with a different sentence.",
    ]
    if has_budgets:
        rules.append(
            "When a line has `max_chars`, stay within it by choosing shorter wording that keeps "
            "the meaning. Do not truncate mid-sentence."
        )
    if glossary:
        terms = "; ".join(f'"{k}" -> "{v}"' for k, v in glossary.items())
        rules.append(f"Always render these terms exactly as given: {terms}.")
    return "\n".join(rules)


def shorten_instructions(language: LanguageCode, max_chars: int) -> str:
    return (
        f"Rewrite the given {language_name(language)} line so it is at most {max_chars} "
        "characters while keeping the same meaning, tone and register. Do not censor or add "
        "anything. If you cannot, set refused=true and text to an empty string."
    )


def batch_prompt(
    units: Sequence[DubUnit],
    max_chars: Mapping[int, int] | None,
    context: Sequence[tuple[str, str]],
) -> str:
    lines = []
    for u in units:
        line: dict[str, object] = {"id": u.id, "text": u.text}
        if u.speaker:
            line["speaker"] = u.speaker
        if max_chars and u.id in max_chars:
            line["max_chars"] = max_chars[u.id]
        lines.append(line)
    payload: dict[str, object] = {"lines": lines}
    if context:
        payload["context_before"] = [{"source": s, "translation": t} for s, t in context]
    return json.dumps(payload, ensure_ascii=False)


def make_batches(units: Sequence[DubUnit]) -> list[list[DubUnit]]:
    batches: list[list[DubUnit]] = []
    current: list[DubUnit] = []
    size = 0
    for unit in units:
        if current and (len(current) >= MAX_BATCH_UNITS or size + len(unit.text) > MAX_BATCH_CHARS):
            batches.append(current)
            current, size = [], 0
        current.append(unit)
        size += len(unit.text)
    if current:
        batches.append(current)
    return batches
