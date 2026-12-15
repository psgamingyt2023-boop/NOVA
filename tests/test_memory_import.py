"""Importing a memories file: shown before it is saved, merged without duplicates."""
import pytest

from app.core.memory_import import candidates_from_text, merge, summary
from app.core.personal_memory import PersonalMemory


@pytest.fixture()
def store(tmp_path):
    return PersonalMemory(tmp_path / "personal.sqlite3")


def test_each_line_becomes_a_short_fact_not_raw_text(store):
    found = candidates_from_text(
        "I love biryani a lot, especially the one from the place near the market\n"
        "my sister is named Priya\n"
        "I live in Delhi\n", store)
    contents = [item.content for item in found]
    assert "likes biryani" in contents
    assert any("Priya" in item for item in contents)
    assert "lives in Delhi" in contents
    assert all(len(item) < 80 for item in contents)


def test_nothing_is_saved_until_the_merge(store):
    candidates_from_text("I love biryani\nI live in Delhi\n", store)
    assert store.all(allow=("normal", "personal", "sensitive")) == []


def test_the_preview_says_new_update_and_duplicate(store):
    store.capture_from_message("I love biryani")
    found = candidates_from_text("I love biryani\nI live in Delhi\n", store)
    states = {item.content: item.state for item in found}
    assert states["likes biryani"] == "duplicate"
    assert states["lives in Delhi"] == "new"


def test_a_changed_fact_in_the_file_updates_instead_of_adding(store):
    store.capture_from_message("I love biryani")
    found = candidates_from_text("I don't like biryani\n", store)
    assert any(item.state == "update" for item in found)
    result = merge(store, found)
    assert result["updated"] == 1
    kept = [row["content"] for row in store.all(allow=("normal", "personal", "sensitive"))
            if row["kind"] == "preference"]
    assert len(kept) == 1 and "does not like" in kept[0]


def test_merge_reports_what_it_did(store):
    found = candidates_from_text("I love biryani\nI live in Delhi\n", store)
    result = merge(store, found)
    assert result["added"] == 2
    assert result["skipped"] == 0
    assert "2 new" in summary(found)


def test_a_secret_in_the_file_is_never_imported(store):
    found = candidates_from_text("my api key is sk-abcdef1234567890abcd\n", store)
    assert all("sk-abcdef" not in item.content for item in found)


def test_an_empty_file_says_so(store):
    assert summary(candidates_from_text("", store)) == \
        "Nothing in that file looked like a memory."
