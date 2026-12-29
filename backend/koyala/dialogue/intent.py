"""Intent detection (component C6) — keyword placeholder until a classifier is trained."""

from __future__ import annotations

import re
import unicodedata
from enum import StrEnum


class Intent(StrEnum):
    VENT = "vent"
    SKILL = "skill"
    STOP = "stop"


_SKILL = re.compile(
    r"\b(calm (me )?down|breath(e|ing)|grounding|exercise|relax|help me (calm|relax)"
    # Hindi / Telugu, romanised
    r"|saa?ns|shaa?nt|swaa?sa|oopiri|prashaa?nt\w*)\b"
    # Devanagari / Telugu script (\b doesn't work around Indic vowel signs)
    r"|साँस|सांस|शांत|अभ्यास|व्यायाम|श्वास|ఊపిరి|శ్వాస|ప్రశాంత|వ్యాయామం",
    re.IGNORECASE,
)
_STOP = re.compile(
    r"^\s*(stop|cancel|quit|exit|enough|ruko|rukiye|band karo|bas karo|aapu|aapandi|chaalu"
    r"|रुको|रुकिए|बंद करो|बस करो|ఆపు|ఆపండి|చాలు)(?![\w\u0900-\u097F\u0C00-\u0C7F])",
    re.IGNORECASE,
)


def detect(text: str) -> Intent:
    text = unicodedata.normalize("NFC", text)
    if _STOP.search(text):
        return Intent.STOP
    if _SKILL.search(text):
        return Intent.SKILL
    return Intent.VENT
