"""The second pass: gated, strict, scrubbed, and quiet when it fails."""
import json

from app.core.memory_extract import (
    capture_in_background, extract, parse_facts, worth_a_model_call,
)
from app.core.personal_memory import PersonalMemory


def test_noise_never_reaches_a_model_call():
    assert worth_a_model_call("ok") is False
    assert worth_a_model_call("what's the weather") is False
    assert worth_a_model_call("I'm worried about the deadline on Friday") is True


def test_facts_are_parsed_from_a_fenced_reply():
    raw = 'Here you go:\n```json\n{"facts": [{"kind": "person", "subject": "Riya", ' \
          '"content": "my sister Riya lives in Bangalore", "context": "sister"}]}\n```'
    facts = parse_facts(raw)
    assert facts and facts[0]["subject"] == "Riya"


def test_a_bad_reply_is_empty_not_fatal():
    assert parse_facts("I could not find anything.") == []
    assert parse_facts("{not json}") == []


def test_an_unknown_kind_is_dropped():
    raw = json.dumps({"facts": [{"kind": "astrology", "content": "he is a leo"}]})
    assert parse_facts(raw) == []


def test_extract_never_raises_when_the_model_fails():
    def boom(prompt):
        raise RuntimeError("provider down")

    assert extract("I'm trying to fix the mic", ask=boom) == []


def test_extraction_scrubs_a_secret_before_it_is_stored(tmp_path):
    store = PersonalMemory(tmp_path / "personal.sqlite3")

    def fake_ask(prompt):
        return json.dumps({"facts": [{
            "kind": "self", "content": "my key is sk-abcdef1234567890abcd",
        }]})

    thread = capture_in_background(store, "I'm testing my key sk-abcdef1234567890abcd today",
                                   ask=fake_ask)
    thread.join(timeout=5)
    stored = " ".join(row["content"] for row in store.all(allow=("normal", "personal")))
    assert "sk-abcdef1234567890abcd" not in stored
