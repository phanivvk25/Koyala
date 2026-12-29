import pytest
from fastapi.testclient import TestClient

from koyala.dialogue.orchestrator import CONTEXT_TURNS
from koyala.dialogue.redact import find_names, redact, redact_conversation
from koyala.main import create_app
from tests.conftest import sign_up


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # English self-introduction, any case.
        ("hi, my name is Ravi Kumar", "hi, my name is [NAME]"),
        ("my name is priya and I feel low", "my name is [NAME] and I feel low"),
        ("you can call me Sam.", "you can call me [NAME]."),
        # English relations need a capitalised name.
        ("my husband Arjun shouts at me", "my husband [NAME] shouts at me"),
        ("my boss, Priya Shah, ignores me", "my boss, [NAME], ignores me"),
        ("my friend said I should talk", "my friend said I should talk"),
        ("I saw Dr. Mehta yesterday", "I saw Dr. [NAME] yesterday"),
        # Hindi, romanised and Devanagari.
        ("mera naam Priya hai", "mera naam [NAME] hai"),
        ("meri behen Neha bahut pareshan hai", "meri behen [NAME] bahut pareshan hai"),
        ("मेरा नाम राहुल शर्मा है", "मेरा नाम [NAME] है"),
        ("मेरे पति सुरेश रोज़ झगड़ते हैं", "मेरे पति [NAME] रोज़ झगड़ते हैं"),
        ("मुझे राजू कहते हैं", "मुझे [NAME] कहते हैं"),
        # Telugu, romanised and script.
        ("naa peru Ravi", "naa peru [NAME]"),
        ("నా పేరు రవి", "నా పేరు [NAME]"),
        ("నా భర్త సురేష్ నన్ను తిడతాడు", "నా భర్త [NAME] నన్ను తిడతాడు"),
    ],
)
def test_names_redacted(text, expected):
    assert redact(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "my name is not important",
        "mera naam kya hai?",
        "I am sad and my name doesn't matter",
        "I feel hopeless",
        "nothing helps, I want to sleep",
    ],
)
def test_no_false_names(text):
    assert redact(text) == text


def test_name_removed_from_later_messages():
    out = redact_conversation(["my husband Arjun drinks", "Arjun hit me again", "arjun left"])
    assert out == ["my husband [NAME] drinks", "[NAME] hit me again", "[NAME] left"]


def test_full_name_also_covers_parts():
    assert find_names(["my name is Ravi Kumar"]) == {"Ravi Kumar", "Ravi", "Kumar"}
    assert redact_conversation(["Kumar here"], context=["my name is Ravi Kumar"]) == ["[NAME] here"]


def test_name_inside_other_word_kept():
    # "Ravi" must not eat into "Ravindra" or "Bravia".
    assert redact("Ravindra and Bravia", names={"Ravi"}) == "Ravindra and Bravia"


def test_patterns_and_names_together():
    assert redact("I'm Kiran's sister, mail me at a@b.com; my name is Asha") == (
        "I'm Kiran's sister, mail me at [EMAIL]; my name is [NAME]"
    )


def test_orchestrator_redacts_names_from_older_turns():
    seen: list[list[str]] = []

    class Capture:
        def generate(self, system, messages):
            seen.append([m.content for m in messages])
            return "I'm listening."

    client = TestClient(create_app(llm=Capture()))
    headers = sign_up(client)
    sid = client.post("/v1/sessions", json={}, headers=headers).json()["session_id"]

    def say(text):
        r = client.post(f"/v1/sessions/{sid}/messages", json={"text": text}, headers=headers)
        assert r.status_code == 200, r.text

    say("my wife Meera and I fight a lot")
    for i in range(CONTEXT_TURNS + 1):
        say(f"work was stressful today, number {i}")
    say("Meera did not talk to me")
    # The introduction has scrolled out of the window but the name is still removed.
    assert not any("Meera" in m for m in seen[-1])
    assert seen[-1][-1] == "[NAME] did not talk to me"
