"""Helpers that keep content (text, audio, frames) out of logs and spans (ADR 0005)."""

import hashlib


def fingerprint(text: str) -> str:
    """A content-free descriptor of ``text``: length and a short hash, never the text."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
    return f"<text len={len(text)} sha={digest}>"
