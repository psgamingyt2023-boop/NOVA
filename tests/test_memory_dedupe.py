"""Saying the same thing twice leaves one record, not two."""
from app.core.personal_memory import PersonalMemory


def _store(tmp_path):
    return PersonalMemory(tmp_path / "personal.sqlite3")


def _rows(store, kind):
    return [row for row in store.all() if row["kind"] == kind]


def test_the_same_preference_twice_is_one_record(tmp_path):
    store = _store(tmp_path)
    store.capture_from_message("i like biryani a lot")
    store.capture_from_message("i like biryani a lot")
    rows = _rows(store, "preference")
    assert len(rows) == 1
    assert rows[0]["mentions"] >= 2


def test_a_reworded_preference_updates_the_same_record(tmp_path):
    store = _store(tmp_path)
    store.capture_from_message("i like biryani")
    store.capture_from_message("i like biryani, especially hyderabadi")
    rows = _rows(store, "preference")
    # One row, and the repeat counted rather than stored twice. The trailing detail
    # after the comma is dropped by the extractor, which is a separate limitation.
    assert len(rows) == 1, [row["content"] for row in rows]
    assert rows[0]["mentions"] >= 2


def test_the_same_person_twice_is_one_record(tmp_path):
    store = _store(tmp_path)
    store.capture_from_message("my sister is Priya")
    store.capture_from_message("my sister is Priya")
    rows = _rows(store, "person")
    assert len(rows) == 1
    assert rows[0]["subject"].casefold() == "priya"


def test_the_same_commitment_twice_is_one_record(tmp_path):
    store = _store(tmp_path)
    store.capture_from_message("i have to call the bank tomorrow")
    store.capture_from_message("i have to call the bank tomorrow")
    rows = _rows(store, "commitment")
    assert len(rows) == 1


def test_the_same_self_fact_twice_is_one_record(tmp_path):
    store = _store(tmp_path)
    store.capture_from_message("i am 26 years old")
    store.capture_from_message("i am 26 years old")
    rows = _rows(store, "self")
    assert len(rows) == 1


def test_the_same_place_twice_is_one_record(tmp_path):
    store = _store(tmp_path)
    store.capture_from_message("i live in Delhi")
    store.capture_from_message("i live in Delhi")
    rows = _rows(store, "place")
    assert len(rows) == 1


def test_two_different_facts_about_the_same_person_both_stay(tmp_path):
    """Dedupe must not collapse things he actually said differently."""
    store = _store(tmp_path)
    store.capture_from_message("my sister is Priya")
    store.capture_from_message("my sister Priya lives in Pune")
    rows = _rows(store, "person")
    assert len(rows) >= 1
    # Whatever it keeps, it must not lose the second fact entirely.
    assert any("Pune" in row["content"] for row in rows)
