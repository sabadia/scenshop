"""Subtitle cue building and SRT/VTT formatting. Pure functions."""

import textwrap
from dataclasses import dataclass

MAX_CHARS = 42
MAX_LINES = 2
MIN_CUE_S = 0.6


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    lines: tuple[str, ...]


def wrap_text(text: str, width: int = MAX_CHARS) -> list[str]:
    """Wrap on spaces; text without spaces (CJK) is cut at ``width`` characters."""
    text = " ".join(text.split())
    if not text:
        return []
    if " " not in text:
        return [text[i : i + width] for i in range(0, len(text), width)]
    return textwrap.wrap(text, width=width, break_long_words=True, break_on_hyphens=False)


def pages(lines: list[str], per_page: int = MAX_LINES) -> list[list[str]]:
    return [lines[i : i + per_page] for i in range(0, len(lines), per_page)]


def build_cues(items: list[tuple[float, float, str]]) -> list[Cue]:
    """``items`` are ``(start, end, text)``. Long text is split into consecutive cues."""
    cues: list[Cue] = []
    for index, (start, end, text) in enumerate(items):
        chunks = pages(wrap_text(text))
        if not chunks:
            continue
        limit = items[index + 1][0] if index + 1 < len(items) else None
        end = max(end, start + MIN_CUE_S)
        if limit is not None:
            end = max(min(end, limit), start + 0.1)
        total = sum(len(" ".join(c)) for c in chunks) or 1
        cursor = start
        for chunk in chunks:
            share = len(" ".join(chunk)) / total
            chunk_end = min(cursor + (end - start) * share, end)
            cues.append(Cue(cursor, chunk_end, tuple(chunk)))
            cursor = chunk_end
    return cues


def _ts(seconds: float, sep: str) -> str:
    ms = round(max(seconds, 0.0) * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def format_srt(cues: list[Cue]) -> str:
    blocks = [
        f"{i}\n{_ts(c.start, ',')} --> {_ts(c.end, ',')}\n" + "\n".join(c.lines)
        for i, c in enumerate(cues, start=1)
    ]
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def format_vtt(cues: list[Cue]) -> str:
    blocks = [f"{_ts(c.start, '.')} --> {_ts(c.end, '.')}\n" + "\n".join(c.lines) for c in cues]
    return "WEBVTT\n\n" + "\n\n".join(blocks) + ("\n" if blocks else "")
