import pytest

from app.core.memory_store import MemoryStore, infer_category, is_sensitive, suggest_memory


def test_memory_requires_confirmation_candidate_and_saves_locally(tmp_path):
    candidate = suggest_memory("My dream is to visit Kyoto someday!")
    assert candidate == "visit Kyoto someday"
    store = MemoryStore(tmp_path / "private" / "memory.sqlite3")
    saved = store.add(candidate, "dream")
    assert saved["added"] is True
    assert store.list_all()[0]["content"] == candidate


def test_duplicate_memory_is_not_duplicated(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite3")
    assert store.add("I like astronomy")["added"] is True
    assert store.add("I like astronomy")["added"] is False
    assert len(store.list_all()) == 1


def test_memory_suggestions_ignore_sensitive_details():
    assert suggest_memory("My diagnosis is ...") is None
    assert suggest_memory("My password is hunter2") is None
    assert is_sensitive("My API key is abc123")


def test_sensitive_memory_is_rejected_even_when_explicit(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite3")
    with pytest.raises(ValueError):
        store.add("My bank account number is 123456")


def test_relevant_memories_are_selected_by_keyword_and_can_be_deleted(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite3")
    first = store.add("Dream to visit Kyoto", "dream")
    store.add("Prefers science fiction books", "preference")
    assert store.relevant("Plan a Kyoto trip") == ["Dream to visit Kyoto"]
    assert store.delete(first["id"]) is True
    assert store.list_all()[0]["content"] == "Prefers science fiction books"


def test_clear_removes_all_memories(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite3")
    store.add("Likes astronomy")
    store.clear()
    assert store.list_all() == []


def test_memory_category_supports_broader_topic_recall(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite3")
    store.add("visit Kyoto someday", infer_category("My dream is to visit Kyoto someday"))
    assert store.list_all()[0]["category"] == "travel"
    assert store.relevant("Suggest a holiday destination") == ["visit Kyoto someday"]


def test_goal_category_can_match_future_planning_queries(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite3")
    store.add("become a software developer", infer_category("My goal is to become a software developer"))
    assert store.relevant("career advice for my future") == ["become a software developer"]


def test_a_corrupt_database_is_set_aside_not_fatal(tmp_path):
    from pathlib import Path

    from app.core.memory_store import MemoryStore

    path = tmp_path / "memory.sqlite3"
    path.write_bytes(b"this is not a sqlite database at all" * 50)
    store = MemoryStore(path)
    assert store.recovered_from is not None
    assert Path(store.recovered_from).exists()
    # The new database works, and the old bytes are still on disk.
    assert store.add("Likes filter coffee")["added"] is True
    assert store.list_all()
    assert Path(store.recovered_from).read_bytes().startswith(b"this is not")


def test_a_read_failure_returns_nothing_instead_of_raising(tmp_path, monkeypatch):
    import sqlite3
    from app.core.memory_store import MemoryStore

    store = MemoryStore(tmp_path / "memory.sqlite3")

    def broken(self):
        raise sqlite3.DatabaseError("disk image is malformed")

    monkeypatch.setattr(MemoryStore, "_connect", broken)
    assert store.list_all() == []
    assert store.relevant("coffee") == []
    assert store.format_context("coffee") == ""
