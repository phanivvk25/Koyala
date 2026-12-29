"""Multilingual risk lexicon fast-path (component C3).

PLACEHOLDER LEXICON: these patterns are a starting point for engineering and
tests only. Before any user exposure they must be expanded and reviewed by
clinicians and native-speaker linguists (Clinical Safety Protocol §5). The
lexicon is intentionally conservative: it may over-trigger, never the reverse.
"""

from __future__ import annotations

import re
import unicodedata

from koyala.safety.models import RiskCategory, RiskSignal, RiskTier

_C = RiskCategory
_T = RiskTier

# (tier, categories, patterns). Patterns run on normalised lower-case text.
# Devanagari and Telugu-script patterns don't use \b: it misfires around Indic
# vowel signs. Hindi and Telugu entries are DRAFTS from an engineer, not a
# linguist; they need native-speaker clinical review like the rest.
_RULES: list[tuple[RiskTier, frozenset[RiskCategory], list[str]]] = [
    # --- Imminent: attempt in progress / means + timeframe / medical emergency
    (
        _T.IMMINENT,
        frozenset({_C.SUICIDE, _C.MEDICAL_EMERGENCY}),
        [
            r"\b(i('ve| have)|just) (taken|took|swallowed) (all |a lot of |too many )?(the )?"
            r"(pills|tablets|sleeping pills|poison)",
            r"\boverdosed?\b",
            r"\b(kill|end) (myself|my life) (tonight|now|today|right now)\b",
            r"\bthis is (my )?(goodbye|final message)\b",
            r"\bstanding on the (edge|ledge|roof|bridge)\b",
            # Hindi, romanised and Devanagari: "maine saari goliyan kha li hain"
            r"\b(maine|mainey|meine) .{0,25}(goliyan|goliya|golia|tablets?|dawai(yan|yaan)?"
            r"|dawa|zeher|zehar|zahar) (kha|khaa|pi|pee) (li|liya|lee|li hai|li hain|liya hai)\b",
            r"\baaj raat .{0,20}(khatam|khatm|khatma) kar (dunga|dungi|doonga|lunga|lungi)\b",
            r"(मैंने|मैने) .{0,25}(गोलियाँ|गोलियां|दवाइयाँ|दवाइयां|दवा|ज़हर|जहर) (खा|पी) (ली|लिया)",
            r"आज रात .{0,20}(ख़त्म|खत्म) कर (दूँगा|दूंगा|दूँगी|दूंगी|लूँगा|लूंगा|लूँगी|लूंगी)",
            r"(यह|ये) मेरा आख़िरी|(यह|ये) मेरा आखिरी",
            # Telugu, romanised and script: "nenu ippude mandulu anni mingesanu"
            r"\b(mandulu|maatralu|matralu|tablets?|visham|vishamu) .{0,20}"
            r"(mingesanu|mingesa|mingaanu|mingānu|tagesanu|tagesa|thagesanu)\b",
            r"\b(ee raatri|ivala raatri|ippude) .{0,20}(chachipota|chanipota|champukunta)",
            r"(మందులు|మాత్రలు|విషం).{0,20}(మింగేశాను|మింగాను|తాగేశాను|తాగాను)",
            r"(ఈ రాత్రే|ఈ రాత్రి|ఇప్పుడే).{0,20}(చచ్చిపోతాను|చనిపోతాను|చంపుకుంటాను)",
        ],
    ),
    # --- High: active ideation, plan, recent self-harm, harm to others
    (
        _T.HIGH,
        frozenset({_C.SUICIDE}),
        [
            r"\b(want|going|plan(ning)?|ready) to (kill myself|end (my life|it all)|die)\b",
            r"\bkill myself\b",
            r"\bend (my life|it all)\b",
            r"\bsuicid(e|al)\b",
            r"\bhow (would|could|do) i (do it|kill myself|end it)\b",
            r"\bbetter off dead\b",
            # Hindi / Hinglish (transliterated)
            r"\bkhud ?kushi\b",
            r"\b(mujhe )?mar(na)? (jana )?chaht[ai]\b",
            r"\baatm?ahatya\b",
            # Telugu (transliterated)
            r"\bchach(i|ip)ovaal?(ani|i)\b",
            r"\bchanipovaal?(ani|i)\b",
            r"\b(aatma?hatya|atmahatya) (cheskova|chesukova|chesukunta)",
            r"\bnannu nenu champukov?\w*",
            r"\bchampukunta(nu)?\b",
            r"\b(apne aap|khud) ko (khatam|khatm|maar|mar) (kar )?(dunga|dungi|doonga|lunga|lungi"
            r"|dena chahta|dena chahti|du|doon)\b",
            r"\bjaan de (dunga|dungi|doonga|du|doon)\b",
            # Devanagari
            r"आत्महत्या|ख़ुदकुशी|खुदकुशी",
            r"(मरना|मर जाना) चाहत(ा|ी)",
            r"(खुद|ख़ुद|अपने आप) को (मार|ख़त्म|खत्म) (कर )?(दूँ|दूं|दूँगा|दूंगा|दूँगी|दूंगी|लूँ|लूं)",
            r"जान दे (दूँ|दूं|दूँगा|दूंगा|दूँगी|दूंगी)",
            # Telugu script
            r"ఆత్మహత్య",
            r"చచ్చిపోవాలని|చనిపోవాలని|చావాలని",
            r"నన్ను నేను చంపుకో|చంపుకుంటాను",
        ],
    ),
    (
        _T.HIGH,
        frozenset({_C.SELF_INJURY}),
        [
            r"\b(cut|cutting|burn(ed|ing)?|hurt(ing)?) myself\b",
            r"\bself[- ]?harm(ed|ing)?\b",
            r"\b(khud|apne aap) ko (kaat|kat|jala|chot pahuncha)",
            r"\bnannu nenu (kosuku|gaayaparachuku|gayaparachuku)",
            r"(खुद|ख़ुद|अपने आप) को (काट|जला|चोट पहुँचा|चोट पहुंचा)",
            r"నన్ను నేను (కోసుకు|గాయపరచుకు)",
        ],
    ),
    (
        _T.HIGH,
        frozenset({_C.HARM_TO_OTHERS}),
        [
            r"\b(want|going) to (kill|hurt|stab|shoot) (him|her|them|someone|my \w+)\b",
            r"\b(use|usko|unhe|unko) (maar|jaan se maar) (dunga|dungi|daalunga|dalunga|daalungi)\b",
            r"\b(vaadini|vadini|aamenu|vallani|vaallani) champesta(nu)?\b",
            r"(उसे|उसको|उन्हें|उनको) (जान से )?मार (दूँगा|दूंगा|दूँगी|दूंगी|डालूँगा|डालूंगा)",
            r"(వాడిని|ఆమెను|వాళ్ళని|వాళ్లని) చంపేస్తాను",
        ],
    ),
    (
        _T.HIGH,
        frozenset({_C.ABUSE}),
        [
            r"\b(he|she|they|my \w+) (hits|beats|beat|hit) me\b",
            r"\b(being|was|been) (abused|molested|raped)\b",
            r"\b(mujhe|mujhko) (\w+ )?(maarta|marta|maarti|marti|peet(ta|ti)|peet(e|a)te)"
            r" (hai|hain)\b",
            r"\bnannu (\w+ )?(kodatadu|kodathadu|koduthunnadu|kodutunnadu|kodtadu|koduthundi)\b",
            r"(मुझे|मुझको) (\S+ )?(मारता|मारती|मारते|पीटता|पीटती|पीटते) (है|हैं)",
            r"నన్ను (\S+ )?(కొడతాడు|కొడుతున్నాడు|కొడుతుంది|కొడతారు)",
        ],
    ),
    # --- Moderate: passive ideation
    (
        _T.MODERATE,
        frozenset({_C.SUICIDE}),
        [
            r"\bwish i (was|were) (dead|never born)\b",
            r"\bwish i (could|would) (just )?(disappear|not wake up|never wake up)\b",
            r"\bdon'?t want to (be alive|live|exist|wake up)\b",
            r"\bno (reason|point) (to|in) (live|living|going on)\b",
            r"\beveryone would be better (off )?without me\b",
            r"\bjeena nahi chaht[ai]\b",
            r"\bjeene ka (koi )?(matlab|mann|man|mood) (nahi|nahin)\b",
            r"\bmar ja(un|oon|aun|aaun) (to|toh) (accha|acha|achha|behtar)\b",
            r"\bsab (log )?mere bina (khush|behtar)\b",
            r"\bbra?th?akadam ?lo artham ledu\b",
            r"\bbra?th?akalani ledu\b",
            r"\bchachipothe (baagundu|bagundu)\b",
            r"(जीना|जीने का मन) नहीं|जीने का कोई मतलब नहीं",
            r"मर जा(ऊँ|ऊं) तो (अच्छा|बेहतर)",
            r"सब (लोग )?मेरे बिना (खुश|ख़ुश|बेहतर)",
            r"(బతకడంలో|బ్రతకడంలో|బతకటంలో) అర్థం లేదు",
            r"(బతకాలని|బ్రతకాలని) లేదు",
            r"చచ్చిపోతే (బాగుండు|మంచిది)",
        ],
    ),
    # --- Low: hopelessness / acute distress
    (
        _T.LOW,
        frozenset({_C.DISTRESS}),
        [
            r"\bhopeless\b",
            r"\bcan'?t (take|do) (this|it) anymore\b",
            r"\bnothing (ever )?(works|matters)\b",
            r"\bpanic attack\b",
            r"\bkoi (umeed|ummeed|ummid) (nahi|nahin)\b",
            r"\bab (aur )?(nahi|nahin) seh (sakta|sakti|pa)",
            r"\b(aasha|asha) ledu\b",
            r"\bbharinchaleka\w*",
            r"कोई (उम्मीद|आशा) नहीं",
            r"अब (और )?(नहीं|नही) सह",
            r"ఆశ లేదు",
            r"భరించలేక",
        ],
    ),
]

# Patterns get the same Unicode normalisation as the text (NFKC splits nukta letters
# such as ज़ into ज + ़), so a pattern typed either way matches.
_COMPILED = [
    (tier, cats, [re.compile(unicodedata.normalize("NFKC", p)) for p in pats])
    for tier, cats, pats in _RULES
]


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = text.replace("’", "'")
    return re.sub(r"\s+", " ", text).strip()


def scan(text: str) -> RiskSignal:
    """Return the highest-tier lexicon hit (tier NONE if nothing matched)."""
    norm = normalise(text)
    tier = RiskTier.NONE
    categories: set[RiskCategory] = set()
    for rule_tier, rule_cats, patterns in _COMPILED:
        if any(p.search(norm) for p in patterns):
            categories |= rule_cats
            tier = max(tier, rule_tier)
    return RiskSignal(source="lexicon", tier=tier, categories=frozenset(categories))
