"""What NOVA keeps about him: short facts, no duplicates, updated in place."""
import pytest

from app.core.personal_memory import PersonalMemory


@pytest.fixture()
def memory(tmp_path):
    return PersonalMemory(tmp_path / "personal.sqlite3")


def contents(memory, kind=None):
    rows = memory.all(limit=200, allow=("normal", "personal", "sensitive"))
    return [row["content"] for row in rows if kind is None or row["kind"] == kind]


def test_it_stores_the_fact_not_the_whole_sentence(memory):
    memory.capture_from_message(
        "hey so basically I really love biryani and I was thinking about ordering some "
        "tonight from that place near the market")
    kept = contents(memory, "preference")
    assert kept == ["likes biryani"], kept


def test_small_talk_is_not_kept(memory):
    for line in ("ok", "what's the time", "can you open chrome", "hmm nice"):
        memory.capture_from_message(line)
    assert contents(memory) == []


def test_a_changed_preference_updates_the_same_memory(memory):
    memory.capture_from_message("I love biryani")
    memory.capture_from_message("honestly I don't like biryani now")
    kept = contents(memory, "preference")
    assert len(kept) == 1, kept
    assert "does not like biryani" in kept[0]


def test_the_same_fact_twice_is_one_memory(memory):
    memory.capture_from_message("I live in Delhi")
    memory.capture_from_message("I live in Delhi")
    assert contents(memory, "place") == ["lives in Delhi"]


def test_a_person_is_stored_once_with_their_name(memory):
    memory.capture_from_message("my sister is named Priya")
    memory.capture_from_message("Priya is my sister")
    people = contents(memory, "person")
    assert len(people) == 1
    assert "Priya" in people[0]


def test_the_raw_sentence_is_not_kept_in_memories(memory):
    sentence = "hey so basically I really love biryani and I was thinking about ordering"
    memory.capture_from_message(sentence)
    assert all(sentence not in row for row in contents(memory))


def test_a_commitment_is_kept_as_a_short_fact(memory):
    memory.capture_from_message("I have to call the bank tomorrow about the card")
    kept = contents(memory, "commitment")
    assert kept and kept[0].startswith("has to call the bank")
    assert len(kept[0]) < 60
