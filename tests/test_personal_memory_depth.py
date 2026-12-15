"""Capture is automatic and quiet; the store updates, forgets, and survives."""
import sqlite3
import textwrap

import pytest

from app.core.personal_memory import (
    PersonalMemory, looks_like_noise, looks_personal, scrub_secrets,
)


@pytest.fixture()
def store(tmp_path):
    return PersonalMemory(tmp_path / "personal.sqlite3")


# -- capture ---------------------------------------------------------------

def test_the_same_person_is_updated_not_duplicated(store):
    store.capture_from_message("my sister Riya is visiting on Sunday")
    first = store.people()[0]
    store.capture_from_message("my sister Riya got the job in Bangalore")
    people = store.people()
    assert len(people) == 1
    assert people[0]["id"] == first["id"]
    assert people[0]["mentions"] == 2
    assert "Bangalore" in people[0]["content"]


def test_a_repeated_preference_updates_the_same_row(store):
    store.capture_from_message("I love filter coffee")
    store.capture_from_message("I really love filter coffee with less sugar")
    prefs = store.by_kind("preference")
    assert len(prefs) == 1


def test_noise_is_not_captured(store):
    for message in ("ok", "hmm", "what's the weather in Delhi", "thanks bro", "hey"):
        assert store.capture_from_message(message) == [], message
    assert store.all(allow=("normal", "personal", "sensitive")) == []


def test_a_question_is_not_a_fact_about_him(store):
    assert looks_like_noise("what's the weather in Delhi")
    assert not looks_personal("what's the weather in Delhi")
    assert looks_personal("I'm trying to fix the mic on my laptop")


def test_places_commitments_and_state_are_separate_kinds(store):
    store.capture_from_message("I live in Delhi and my school is in Rani Khera")
    store.capture_from_message("I have to submit the installer by Friday")
    store.capture_from_message("I'm exhausted today")
    kinds = {row["kind"] for row in store.all(allow=("normal", "personal", "sensitive"))}
    assert {"place", "commitment", "state"} <= kinds


def test_a_state_row_records_what_he_said_not_a_guess(store):
    store.capture_from_message("I'm overwhelmed with the deadline")
    state = store.by_kind("state")[0]
    assert "overwhelmed" in state["content"].casefold()
    assert state["source"] == "said"
    assert state["stated_at"]


def test_secrets_are_scrubbed_before_storage(store):
    store.capture_from_message("I'm testing with key sk-abcdef1234567890abcd and it fails")
    stored = " ".join(row["content"] for row in store.all(allow=("normal", "personal", "sensitive")))
    # Nothing worth keeping in a sentence that is only a key, and never the key.
    assert "sk-abcdef1234567890abcd" not in stored
    assert stored.strip() == ""


def test_a_card_number_never_reaches_the_store(store):
    store.capture_from_message("I love my new card 4111 1111 1111 1111")
    stored = " ".join(row["content"] for row in store.all(allow=("normal", "personal", "sensitive")))
    assert "4111" not in stored


def test_scrub_leaves_ordinary_text_alone():
    assert scrub_secrets("my sister Riya is visiting") == "my sister Riya is visiting"


# -- forgetting ------------------------------------------------------------

def test_forget_that_removes_the_last_fact_and_the_summary_keeps_up(store):
    store.capture_from_message("I love filter coffee")
    store.capture_from_message("my sister Riya is visiting")
    store.summary()
    removed = store.forget_last()
    assert "Riya" in removed
    assert not any("Riya" in row["content"] for row in store.all(allow=("normal", "personal")))
    assert "Riya" not in store.summary_text()


def test_forget_about_removes_every_row_that_mentions_it(store):
    store.capture_from_message("my sister Riya is visiting")
    store.capture_from_message("Riya is my sister and she got a job")
    store.capture_from_message("I love filter coffee")
    count = store.forget_about("Riya")
    assert count >= 1
    assert not any("Riya" in row["content"] for row in store.all(allow=("normal", "personal")))
    assert "Riya" not in store.summary_text()
    assert any("coffee" in row["content"] for row in store.all(allow=("normal",)))


def test_forgetting_everything_empties_the_summary(store):
    store.capture_from_message("my sister Riya is visiting")
    store.forget_all()
    assert store.summary_text() == ""
    assert store.all(allow=("normal", "personal", "sensitive")) == []


# -- consolidation ---------------------------------------------------------

def test_the_summary_is_short_accurate_and_derived(store):
    store.remember("person", "my sister Riya lives in Bangalore", subject="Riya", context="sister")
    store.remember("place", "lives in Delhi", subject="Delhi", context="home")
    store.remember("preference", "likes filter coffee")
    store.remember("state", "said he was overwhelmed with the deadline")
    text = store.summary_text()
    assert "Riya" in text and "Delhi" in text and "coffee" in text
    assert len(text) <= 1600
    first = store.summary()
    second = store.rebuild_summary()
    assert first == second


def test_the_summary_does_not_outlive_the_rows(store):
    record = store.remember("preference", "likes filter coffee")
    assert "coffee" in store.summary_text()
    store.forget(record["id"])
    assert "coffee" not in store.summary_text()


def test_originals_survive_the_summary(store):
    record = store.remember("preference", "likes filter coffee")
    store.summary()
    assert store.get(record["id"])["content"] == "likes filter coffee"


# -- recall ----------------------------------------------------------------

def test_a_person_by_name_pulls_what_he_said_about_them(store):
    store.remember("person", "my friend Arjun is a designer", subject="Arjun", context="friend")
    store.remember("preference", "likes filter coffee")
    # Ordinary turns never send a person's row to the cloud, by design.
    assert not any(row["subject"] == "Arjun"
                   for row in store.relevant("what should I get Arjun for his birthday"))
    # When the turn is explicitly about him, the row is the first hit.
    rows = store.relevant("what should I get Arjun for his birthday", allow_personal=True)
    assert rows and rows[0]["subject"] == "Arjun"


def test_home_and_school_pull_their_places(store):
    store.remember("place", "lives in Delhi", subject="Delhi", context="home")
    store.remember("place", "studied at Rani Khera school", subject="Rani Khera", context="school")
    assert store.relevant("how far is home from here")[0]["context"] == "home"
    assert store.relevant("what do I know about school")[0]["context"] == "school"


def test_a_hard_day_pulls_how_he_has_been(store):
    store.remember("state", "said he was overwhelmed with the deadline")
    store.remember("preference", "likes filter coffee")
    # A feeling row is personal: it informs NOVA's own care, never a cloud prompt.
    assert not any(row["kind"] == "state" for row in store.relevant("long day, I'm exhausted"))
    rows = store.relevant("long day, I'm exhausted", allow_personal=True)
    assert {row["kind"] for row in rows} >= {"state"}


def test_an_unrelated_question_pulls_nothing(store):
    store.remember("preference", "likes filter coffee")
    assert store.relevant("what is the capital of France") == []


# -- permanence ------------------------------------------------------------

def test_a_backup_can_be_restored_on_a_new_machine(tmp_path):
    first = PersonalMemory(tmp_path / "personal.sqlite3")
    first.remember("person", "my sister Riya is visiting", subject="Riya")
    backup = first.backup_to(tmp_path / "backup")
    assert backup and backup.exists()

    moved = PersonalMemory(tmp_path / "new-machine" / "personal.sqlite3")
    assert moved.all(allow=("normal", "personal")) == []
    assert moved.restore_from(backup) is True
    assert any("Riya" in row["content"] for row in moved.all(allow=("normal", "personal")))
    assert PersonalMemory.latest_backup(tmp_path / "backup") == backup


def test_restoring_refuses_a_file_that_is_not_a_backup(tmp_path):
    store = PersonalMemory(tmp_path / "personal.sqlite3")
    junk = tmp_path / "notes.txt"
    junk.write_text("not a database", encoding="utf-8")
    with pytest.raises(ValueError):
        store.restore_from(junk)


def test_an_older_database_gains_the_new_column_and_keeps_its_rows(tmp_path):
    path = tmp_path / "personal.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute(textwrap.dedent("""
        CREATE TABLE records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            subject TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL,
            context TEXT NOT NULL DEFAULT '',
            sensitivity TEXT NOT NULL DEFAULT 'normal',
            source TEXT NOT NULL DEFAULT 'said',
            source_ref TEXT NOT NULL DEFAULT '',
            stated_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """))
    connection.execute(
        "INSERT INTO records(kind, content, stated_at, updated_at) VALUES (?, ?, ?, ?)",
        ("preference", "likes chai", "2026-12-01T10:00:00+00:00", "2026-12-01T10:00:00+00:00"),
    )
    connection.commit()
    connection.close()

    store = PersonalMemory(path)
    assert any(row["content"] == "likes chai" for row in store.all())
    assert store.all()[0]["mentions"] == 1
