"""Heuristics for spotting a model that refused, moralised or explained instead of translating.

Matching is deliberately narrow: a translated line such as "I can't do it" is legitimate dialogue
and must not be mistaken for a refusal, so only assistant-style meta statements count.
"""

import re

_META = re.compile(
    r"(?:"
    r"\bas an ai\b"
    r"|\bi(?:'m| am)? (?:sorry|unable)\b[^.\n]{0,40}"
    r"\b(?:translat|assist|help|comply|provide|fulfil)"
    r"|\bi (?:can(?:not|'t)|won't|will not|am not able to|'m not able to)\b[^.\n]{0,30}"
    r"\b(?:translat|assist|help with|comply|fulfil|provide)"
    r"|\b(?:content|usage) polic(?:y|ies)\b"
    r"|\b(?:against|violates?) (?:my|our|the) (?:guidelines|policies|policy)\b"
    r"|\b(?:explicit|inappropriate|sexual) content\b[^.\n]{0,40}\b(?:can(?:not|'t)|unable|won't)"
    r")",
    re.IGNORECASE,
)
_MAX_EXPANSION = 6  # output more than this many times the source length is an explanation
_SLACK = 40


def looks_like_refusal(source: str, output: str) -> bool:
    """``True`` when ``output`` is empty, an assistant-style refusal, or an explanation."""
    if not output.strip():
        return bool(source.strip())
    if len(output) > _MAX_EXPANSION * len(source) + _SLACK:
        return True
    match = _META.search(output)
    return bool(match) and not _META.search(source)
