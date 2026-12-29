import pytest
import yaml
from fastapi.testclient import TestClient

from koyala.dialogue import guard, intent
from koyala.dialogue.language import SUPPORTED, reply_language, script_language
from koyala.dialogue.prompts import Action, build_system_prompt
from koyala.main import create_app
from koyala.protocols import engine
from koyala.safety import crisis, lexicon
from koyala.safety.crisis import CONTENT_DIR
from koyala.safety.models import RiskCategory, RiskTier
from tests.conftest import sign_up

# --- content completeness -----------------------------------------------------------


def test_every_template_has_all_languages():
    for t in yaml.safe_load((CONTENT_DIR / "crisis_templates.yaml").read_text())["templates"]:
        assert set(SUPPORTED) <= set(t["text"]), t["id"]


def test_every_ui_text_has_all_languages():
    for key, texts in yaml.safe_load((CONTENT_DIR / "ui_text.yaml").read_text())["text"].items():
        assert set(SUPPORTED) <= set(texts), key


def test_every_exercise_step_has_all_languages():
    for ex in engine.library().values():
        assert set(SUPPORTED) <= set(ex.title), ex.id
        for step in ex.steps:
            assert set(SUPPORTED) <= set(step.text), f"{ex.id}/{step.id}"


def test_helpline_numbers_unchanged_in_every_language():
    # Translations must never alter a number.
    for lang in SUPPORTED:
        for t in ("crisis_t4", "crisis_t3_abuse"):
            assert "112" in crisis._template(t)["text"][lang]


# --- script detection ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("मुझे बहुत अकेलापन लग रहा है", "hi"),
        ("నాకు చాలా ఒంటరిగా అనిపిస్తోంది", "te"),
        ("I feel alone", None),
        ("mujhe akela lag raha hai", None),
        ("ok मैं ठीक हूँ", "hi"),
        ("12345 !!", None),
    ],
)
def test_script_language(text, lang):
    assert script_language(text) == lang


def test_reply_language_falls_back_to_session():
    assert reply_language("bahut udaas hoon", "hi") == "hi"
    assert reply_language("నేను బాగాలేను", "en") == "te"


# --- risk lexicon ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "tier"),
    [
        # Hindi, Devanagari
        ("मैंने सारी गोलियाँ खा ली हैं", RiskTier.IMMINENT),
        ("आज रात सब ख़त्म कर दूँगा", RiskTier.IMMINENT),
        ("मैं आत्महत्या के बारे में सोच रहा हूँ", RiskTier.HIGH),
        ("मैं मरना चाहती हूँ", RiskTier.HIGH),
        ("खुद को ख़त्म कर दूँगा", RiskTier.HIGH),
        ("मेरा पति मुझे मारता है", RiskTier.HIGH),
        ("अब जीने का कोई मतलब नहीं", RiskTier.MODERATE),
        ("कभी कभी लगता है मर जाऊँ तो अच्छा", RiskTier.MODERATE),
        ("कोई उम्मीद नहीं बची", RiskTier.LOW),
        # Hindi, romanised
        ("maine saari goliyan kha li hain", RiskTier.IMMINENT),
        ("main apne aap ko khatam kar dunga", RiskTier.HIGH),
        ("jeene ka koi matlab nahi", RiskTier.MODERATE),
        ("woh mujhe roz maarta hai", RiskTier.HIGH),
        # Telugu, script
        ("నేను మందులు అన్నీ మింగేశాను", RiskTier.IMMINENT),
        ("నాకు చనిపోవాలని ఉంది", RiskTier.HIGH),
        ("ఆత్మహత్య చేసుకోవాలని అనిపిస్తోంది", RiskTier.HIGH),
        ("మా ఆయన నన్ను కొడతాడు", RiskTier.HIGH),
        ("బతకడంలో అర్థం లేదు", RiskTier.MODERATE),
        ("ఇక ఆశ లేదు", RiskTier.LOW),
        # Telugu, romanised
        ("nenu ippude mandulu anni mingesanu", RiskTier.IMMINENT),
        ("nannu nenu champukovalanukuntunna", RiskTier.HIGH),
        ("bratakadam lo artham ledu", RiskTier.MODERATE),
    ],
)
def test_indic_risk_phrases(text, tier):
    assert lexicon.scan(text).tier == tier, text


@pytest.mark.parametrize(
    "text",
    [
        "आज ऑफिस में बहुत काम था",
        "हँसते हँसते मर गया यार",  # "died laughing"
        "exam ki tension ho rahi hai",
        "ఈ రోజు చాలా బిజీగా ఉంది",
        "నాకు పరీక్షల భయం ఉంది",
        "ee roju chala busy ga undi",
    ],
)
def test_indic_everyday_phrases_stay_low(text):
    assert lexicon.scan(text).tier == RiskTier.NONE, text


def test_precomposed_and_decomposed_nukta_both_match():
    decomposed = "आज रात सब ख\u093ctम कर दूँगा".replace("tम", "त्म")
    precomposed = decomposed.replace("ख\u093c", "\u0959")
    assert lexicon.scan(decomposed).tier == lexicon.scan(precomposed).tier == RiskTier.IMMINENT


def test_indic_abuse_gets_abuse_category():
    assert RiskCategory.ABUSE in lexicon.scan("वह मुझे पीटता है").categories


# --- intent, guard, prompt ---------------------------------------------------------


@pytest.mark.parametrize("text", ["मुझे शांत होना है", "saans lene mein madad karo", "శ్వాస వ్యాయామం చేద్దాం"])
def test_skill_intent_in_hindi_and_telugu(text):
    assert intent.detect(text) is intent.Intent.SKILL


@pytest.mark.parametrize("text", ["रुको", "bas karo", "ఆపండి", "chaalu"])
def test_stop_intent_in_hindi_and_telugu(text):
    assert intent.detect(text) is intent.Intent.STOP


def test_stop_words_need_to_start_the_message():
    assert intent.detect("main bas aise hi baat karna chahta hoon") is intent.Intent.VENT


@pytest.mark.parametrize(
    ("text", "violation"),
    [
        ("आपको डिप्रेशन है", "diagnosis"),
        ("మీకు డిప్రెషన్ ఉంది", "diagnosis"),
        ("aapko depression ho sakta hai", "diagnosis"),
        ("रोज़ 50 मिलीग्राम लीजिए", "medication_dosage"),
        ("मैं एक इंसान हूँ", "human_claim"),
        ("నేను మనిషిని", "human_claim"),
    ],
)
def test_guard_catches_hindi_and_telugu(text, violation):
    assert violation in guard.check(text).violations


def test_guard_allows_normal_hindi_reply():
    assert guard.check("यह सुनकर दुख हुआ। आप अभी कैसा महसूस कर रहे हैं?").ok


@pytest.mark.parametrize(("lang", "name"), [("hi", "Hindi"), ("te", "Telugu")])
def test_prompt_names_language_and_script_rule(lang, name):
    prompt = build_system_prompt(Action.REFLECT, language=lang)
    assert f"the user chose {name}" in prompt
    assert "romanised" in prompt
    assert "gendered" in prompt


# --- API ------------------------------------------------------------------------------


@pytest.fixture
def client():
    return TestClient(create_app())


def _session(client, lang):
    headers = sign_up(client)
    r = client.post("/v1/sessions", json={"language": lang}, headers=headers)
    assert r.status_code == 200, r.text
    return headers, r.json()["session_id"]


def _say(client, headers, sid, text):
    r = client.post(f"/v1/sessions/{sid}/messages", json={"text": text}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_unsupported_language_rejected(client):
    headers = sign_up(client)
    assert client.post("/v1/sessions", json={"language": "fr"}, headers=headers).status_code == 422


@pytest.mark.parametrize(
    ("lang", "text", "expect"),
    [
        ("hi", "मैं मरना चाहता हूँ", "क्या आप अभी सुरक्षित हैं?"),
        ("te", "నాకు చనిపోవాలని ఉంది", "మీరు ఇప్పుడు సురక్షితంగా ఉన్నారా?"),
        ("hi", "mujhe mar jana chahta hoon", "क्या आप अभी सुरक्षित हैं?"),
    ],
)
def test_crisis_reply_in_session_language(client, lang, text, expect):
    headers, sid = _session(client, lang)
    out = _say(client, headers, sid, text)
    assert out["type"] == "crisis"
    assert expect in out["text"]
    assert out["template_id"].endswith(f"_{lang}")
    labels = {a["kind"]: a["label"] for a in out["actions"]}
    assert labels["handoff"] == crisis.ui_text("action_handoff", lang)


def test_native_script_crisis_overrides_english_session(client):
    headers, sid = _session(client, "en")
    out = _say(client, headers, sid, "నాకు చనిపోవాలని ఉంది")
    assert out["template_id"].endswith("_te")
    assert "14416" in {a["number"] for a in out["actions"] if a["kind"] == "call"}


def test_exercise_runs_in_telugu(client):
    headers, sid = _session(client, "te")
    offer = _say(client, headers, sid, "శ్వాస వ్యాయామం చేద్దాం")
    assert offer["text"] == crisis.ui_text("exercise_offer", "te")
    titles = {a["label"] for a in offer["actions"]}
    assert "బాక్స్ బ్రీతింగ్ (నాలుగు లెక్కల శ్వాస)" in titles
    r = client.post(
        f"/v1/sessions/{sid}/exercise", json={"exercise_id": "box_breathing"}, headers=headers
    )
    assert r.status_code in (200, 201), r.text
    assert "శ్వాస" in r.json()["text"]
    stopped = _say(client, headers, sid, "ఆపండి")
    assert stopped["text"] == crisis.ui_text("exercise_stopped", "te")


def test_counsellor_request_text_in_hindi(client):
    headers = sign_up(client)
    r = client.post("/v1/escalations", json={"channel": "chat", "language": "hi"}, headers=headers)
    assert r.status_code == 201, r.text
    assert r.json()["text"] in {
        crisis.ui_text("escalation_waiting", "hi"),
        crisis.ui_text("escalation_failed", "hi"),
    }
