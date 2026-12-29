"""PII redaction before text leaves Koyala for an external model (TDD §5.3, component C2).

Two passes:
1. Patterns: emails, URLs, phone numbers, Aadhaar-like and PAN-like IDs.
2. Names, without an NER model: names people introduce ("my name is Ravi",
   "mera naam Priya hai", "నా పేరు రవి") or attach to someone close ("my
   husband Arjun", "meri behen Neha", "నా స్నేహితుడు కిరణ్", "Dr. Mehta"), in
   English, Hindi and Telugu, native script or romanised. A name found anywhere
   in the conversation is then removed everywhere in it, so "Arjun" is also
   redacted in a later "Arjun shouted again".

Names mentioned with no such cue ("Arjun shouted") are still missed; an NER
model is the planned next step (docs/04 §5.3).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

NAME = "[NAME]"

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("[EMAIL]", re.compile(r"\b[\w.+-]+@[\w-]+(\.[\w-]+)+\b")),
    ("[URL]", re.compile(r"\b(?:https?://|www\.)\S+", re.IGNORECASE)),
    # Aadhaar: 12 digits, optionally grouped 4-4-4.
    ("[ID_NUMBER]", re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")),
    # PAN: 5 letters, 4 digits, 1 letter.
    ("[ID_NUMBER]", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    # Phone numbers: optional country code, then 10 digits with optional separators.
    ("[PHONE]", re.compile(r"(?<!\d)(?:\+\d{1,3}[\s-]?)?(?:\d[\s-]?){9}\d(?!\d)")),
]

# --- name cues ----------------------------------------------------------------

_LATIN_WORD = r"[A-Za-z][A-Za-z'\-]+"
_CAP_WORD = r"[A-Z][a-z'\-]+"
_DEVA_WORD = r"[\u0900-\u097F]+"
_TELU_WORD = r"[\u0C00-\u0C7F]+"

_EN_RELATIONS = (
    "husband|wife|partner|boyfriend|girlfriend|fiance|fiancee|ex|friend|best friend|"
    "brother|sister|mother|mom|mum|father|dad|son|daughter|cousin|uncle|aunt|"
    "grandmother|grandfather|grandma|grandpa|boss|manager|colleague|coworker|roommate|"
    "teacher|professor|neighbour|neighbor|classmate|therapist|doctor|in-laws?|"
    "mother-in-law|father-in-law|sister-in-law|brother-in-law"
)
_HI_ROMAN_RELATIONS = (
    "pati|patni|biwi|dost|saheli|bhai|bhaiya|behen|bahen|didi|maa|mummy|papa|pita|beta|"
    "beti|chacha|chachi|mama|mami|sasur|saas|devar|nanad|boss|teacher"
)
_HI_RELATIONS = (
    "पति|पत्नी|बीवी|दोस्त|सहेली|भाई|भैया|बहन|दीदी|माँ|मां|मम्मी|पापा|पिता|बेटा|बेटी|"
    "चाचा|चाची|मामा|मामी|ससुर|सास|देवर|ननद"
)
_TE_RELATIONS = (
    "భర్త|భార్య|స్నేహితుడు|స్నేహితురాలు|అన్న|అన్నయ్య|తమ్ముడు|అక్క|చెల్లి|చెల్లెలు|అమ్మ|"
    "నాన్న|కొడుకు|కూతురు|బాబాయ్|పిన్ని|మామయ్య|అత్తయ్య|అత్త|మామ|బాస్"
)
_TE_ROMAN_RELATIONS = (
    "bharta|bharya|snehithudu|snehitudu|friend|anna|annayya|thammudu|tammudu|akka|chelli|"
    "amma|nanna|koduku|kuthuru|kooturu|attha|atta|mama|boss"
)

# Each pattern has one group, `n`, holding the name.
_NAME_CUES: list[re.Pattern[str]] = [
    # English self-introduction: people often type their name in lower case.
    re.compile(
        rf"\b(?:my name is|my name's|name's|i am called|i'm called|call me|they call me)"
        rf"\s+(?P<n>{_LATIN_WORD}(?:\s+{_CAP_WORD})?)",
        re.IGNORECASE,
    ),
    # English relation + Capitalised name: "my husband Arjun", "my boss, Priya Shah".
    re.compile(
        rf"\b(?i:my|our|his|her)\s+(?i:{_EN_RELATIONS})\s*,?\s+(?P<n>{_CAP_WORD}(?:\s+{_CAP_WORD})?)"
    ),
    # Titles: "Dr. Mehta", "Mrs Iyer".
    re.compile(rf"\b(?:Dr|Mr|Mrs|Ms|Miss|Prof)\.?\s+(?P<n>{_CAP_WORD}(?:\s+{_CAP_WORD})?)"),
    # Hindi, romanised: "mera naam Priya hai", "mujhe Raju kehte hain", "meri behen Neha".
    re.compile(rf"\b(?:mera|meraa)\s+naam\s+(?P<n>{_LATIN_WORD})", re.IGNORECASE),
    re.compile(rf"\bmujhe\s+(?P<n>{_LATIN_WORD})\s+(?:kehte|bulate)\b", re.IGNORECASE),
    re.compile(
        rf"\b(?:mera|meri|mere)\s+(?:{_HI_ROMAN_RELATIONS})\s+(?P<n>{_CAP_WORD})", re.IGNORECASE
    ),
    # Hindi, Devanagari.
    re.compile(rf"मेरा\s+नाम\s+(?P<n>{_DEVA_WORD}(?:\s+(?!है|हूँ|हूं){_DEVA_WORD})?)"),
    re.compile(rf"मुझे\s+(?P<n>{_DEVA_WORD})\s+(?:कहते|बुलाते)"),
    re.compile(rf"(?:मेरा|मेरी|मेरे)\s+(?:{_HI_RELATIONS})\s+(?P<n>{_DEVA_WORD})"),
    # Telugu, romanised: "naa peru Ravi", "naa bharta Suresh".
    re.compile(rf"\bn(?:aa|a)\s+peru\s+(?P<n>{_LATIN_WORD})", re.IGNORECASE),
    re.compile(rf"\bn(?:aa|a)\s+(?:{_TE_ROMAN_RELATIONS})\s+(?P<n>{_CAP_WORD})", re.IGNORECASE),
    # Telugu script.
    re.compile(rf"నా\s+పేరు\s+(?P<n>{_TELU_WORD}(?:\s+(?!అండి|కాదు){_TELU_WORD})?)"),
    re.compile(rf"నా\s+(?:{_TE_RELATIONS})\s+(?P<n>{_TELU_WORD})"),
]

# Words a cue can capture that are not names ("my name is not important",
# "mera naam kya hai").
_NOT_NAMES = {
    w.lower()
    for w in (
        "not is was isn't doesn't won't the a an and but so very too just really also only "
        "secret private important unimportant irrelevant nothing nobody anonymous unknown "
        "kya nahi nahin hai hain tha thi ka ki ke koi kuch bhi to toh "
        "sad happy fine okay ok tired here there me myself you him her them "
        "है हैं था थी क्या नहीं कोई कुछ "
        "ఏమిటి ఏంటి కాదు లేదు అండి"
    ).split()
}


def _clean(name: str) -> str | None:
    # Keep the leading run of real words: "Priya hai" -> "Priya", "not important" -> None.
    kept: list[str] = []
    for w in name.split():
        if w.lower() in _NOT_NAMES:
            break
        kept.append(w)
    out = " ".join(kept)
    return out if len(out) >= 2 else None


def find_names(texts: Iterable[str]) -> set[str]:
    names: set[str] = set()
    for text in texts:
        for cue in _NAME_CUES:
            for m in cue.finditer(text):
                name = _clean(m.group("n"))
                if name:
                    names.add(name)
                    # "Priya Shah" also covers a later bare "Priya" or "Shah".
                    names.update(w for w in name.split() if len(w) >= 2)
    return names


def _name_pattern(names: Iterable[str]) -> re.Pattern[str] | None:
    # Longest first so "Priya Shah" wins over "Priya".
    alts = sorted({n for n in names if n}, key=len, reverse=True)
    if not alts:
        return None
    body = "|".join(re.escape(n) for n in alts)
    # Word boundaries that also work for Indic scripts (\b doesn't, around matras).
    edge = r"\w\u0900-\u097F\u0C00-\u0C7F"
    return re.compile(rf"(?<![{edge}])(?:{body})(?![{edge}])", re.IGNORECASE)


def redact(text: str, names: Iterable[str] | None = None) -> str:
    """Redact one message. `names` are extra names known from the rest of the conversation."""
    for placeholder, pattern in _PATTERNS:
        text = pattern.sub(placeholder, text)
    known = find_names([text]) | set(names or ())
    pattern = _name_pattern(known)
    return pattern.sub(NAME, text) if pattern else text


def redact_conversation(texts: Sequence[str], context: Iterable[str] = ()) -> list[str]:
    """Redact `texts`, also removing names introduced in `context` (e.g. older turns)."""
    names = find_names([*context, *texts])
    return [redact(t, names) for t in texts]
