"""Personal records: captured honestly, deleted for real, excluded by default."""
import pytest

from app.core.personal_memory import PersonalMemory, classify_sensitivity


@pytest.fixture()
def store(tmp_path):
    return PersonalMemory(tmp_path / "personal.sqlite3")


def test_a_person_and_their_relationship_are_recorded(store):
    store.capture_from_message("my sister Riya is visiting on Sunday")
    people = store.people()
    assert people, "a mentioned person should be recorded"
    assert people[0]["kind"] == "person"
    assert people[0]["subject"] in ("Riya", "sister")
    assert people[0]["source"] == "said"
    assert people[0]["stated_at"]


def test_preferences_threads_days_and_self_are_separate_kinds(store):
    store.capture_from_message("I love filter coffee")
    store.capture_from_message("I'm working on the NOVA installer")
    store.capture_from_message("today was rough")
    store.capture_from_message("I'm 26 and I live in Delhi")
    kinds = {row["kind"] for row in store.all(allow=("normal", "personal", "sensitive"))}
    assert {"preference", "thread", "day", "self"} <= kinds


def test_capture_does_not_invent_anything_from_a_short_message(store):
    assert store.capture_from_message("ok") == []
    assert store.capture_from_message("hmm") == []
    assert store.all(allow=("normal", "personal", "sensitive")) == []


def test_family_is_personal_and_health_is_sensitive(store):
    store.capture_from_message("my sister Riya is visiting")
    store.capture_from_message("I'm depressed about my report")
    sensitivities = {row["sensitivity"] for row in store.all(allow=("personal", "sensitive"))}
    assert "personal" in sensitivities
    assert "sensitive" in sensitivities
    assert classify_sensitivity("person", "my sister", "sister") == "personal"


def test_deletion_is_real_deletion(store):
    record = store.remember("preference", "Likes filter coffee")
    assert store.get(record["id"]) is not None
    assert store.forget(record["id"]) is True
    assert store.get(record["id"]) is None
    assert record["id"] not in [row["id"] for row in store.all(allow=("normal",))]


def test_personal_and_sensitive_never_reach_an_ordinary_prompt(store):
    store.remember("person", "my sister Riya is a doctor", subject="Riya", sensitivity="personal")
    store.remember("self", "my medical report was bad", sensitivity="sensitive")
    store.remember("preference", "likes filter coffee", sensitivity="normal")

    ordinary = store.format_context("what does he like, coffee, report, Riya")
    assert "filter coffee" in ordinary
    assert "Riya" not in ordinary
    assert "medical report" not in ordinary

    allowed = store.format_context(
        "what does he like, coffee, report, Riya", allow_personal=True
    )
    assert "Riya" in allowed


def test_an_unrelated_question_retrieves_nothing(store):
    store.remember("preference", "likes filter coffee")
    assert store.format_context("what is the capital of France") == ""


def test_editing_an_entry_changes_what_is_stored(store):
    record = store.remember("preference", "likes tea")
    updated = store.update(record["id"], content="likes filter coffee, no sugar")
    assert updated["content"] == "likes filter coffee, no sugar"
    assert updated["updated_at"] >= record["updated_at"]


def test_there_is_no_export_path(store):
    # Nothing in this module may hand the store to another channel.
    for name in ("export", "dump", "share", "to_json", "send"):
        assert not hasattr(store, name)
