"""A session opens with what he was carrying, and asks once."""
from datetime import datetime, timedelta, timezone

from app.core.personal_memory import PersonalMemory
from app.core.session_context import (
    context_block, followup_thread_id, open_threads, opening_line, remember_session,
)


def _store(tmp_path):
    return PersonalMemory(tmp_path / "personal.sqlite3")


def test_an_open_thread_becomes_the_opening_line(tmp_path):
    store = _store(tmp_path)
    store.remember("thread", "working on the NOVA installer", subject="working on")
    assert "installer" in opening_line(store).lower()


def test_nothing_open_means_no_cold_open(tmp_path):
    store = _store(tmp_path)
    assert opening_line(store) == ""
    assert open_threads(store) == []


def test_the_same_thread_is_asked_about_once(tmp_path):
    store = _store(tmp_path)
    store.remember("thread", "working on the NOVA installer", subject="working on")
    first = followup_thread_id(store)
    assert opening_line(store, last_followup=first) == ""


def test_an_old_thread_is_not_dug_up(tmp_path):
    store = _store(tmp_path)
    old = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
    store.remember("thread", "an old project", subject="working on", stated_at=old)
    assert open_threads(store) == []


def test_the_context_block_is_short_and_useful(tmp_path):
    store = _store(tmp_path)
    store.remember("thread", "working on the NOVA installer", subject="working on")
    store.remember("preference", "likes filter coffee")
    block = context_block(store)
    assert "installer" in block
    assert len(block) <= 700


def test_a_session_can_be_recorded_as_one_line(tmp_path):
    store = _store(tmp_path)
    remember_session(store, "fixed the wake word and shipped v0.3.2")
    assert any("wake word" in row["content"] for row in store.all(allow=("normal",)))
    assert remember_session(store, "short") is None
