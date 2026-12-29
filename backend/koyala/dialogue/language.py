"""Supported languages and script-based language detection."""

from __future__ import annotations

SUPPORTED = ("en", "hi", "te")
NAMES = {"en": "English", "hi": "Hindi", "te": "Telugu"}
SCRIPTS = {"hi": "Devanagari", "te": "Telugu script"}

_RANGES = {"hi": (0x0900, 0x097F), "te": (0x0C00, 0x0C7F)}


def script_language(text: str) -> str | None:
    """ "hi" or "te" when most letters are Devanagari or Telugu script, else None.

    Romanised Hindi or Telugu reads as None: it can't be told from English by
    script alone, so the session's language is used for it.
    """
    counts = {lang: 0 for lang in _RANGES}
    letters = 0
    for ch in text:
        if not ch.isalpha():
            continue
        letters += 1
        for lang, (lo, hi) in _RANGES.items():
            if lo <= ord(ch) <= hi:
                counts[lang] += 1
    if not letters:
        return None
    lang, n = max(counts.items(), key=lambda kv: kv[1])
    return lang if n * 2 > letters else None


def reply_language(text: str, session_language: str) -> str:
    """Language for fixed texts (crisis templates, buttons) in reply to `text`."""
    return script_language(text) or session_language
