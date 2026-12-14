"""The learned profile: what it notices, and what it refuses to invent."""
from datetime import datetime

from app.core.learned_profile import PersonaStore, build_profile, render_profile


def _store(tmp_path):
    return PersonaStore(tmp_path / "persona.sqlite3")


def test_an_empty_profile_renders_as_nothing():
    assert render_profile(build_profile([])) == ""
    assert build_profile([]).empty


def test_a_few_short_hinglish_messages_teach_it_that():
    rows = [
        {"role": "user", "text": "bhai notepad khol do", "at": "2026-12-14T22:10:00"},
        {"role": "user", "text": "kal ka plan kya hai", "at": "2026-12-14T22:12:00"},
        {"role": "user", "text": "theek hai abhi karo", "at": "2026-12-14T22:14:00"},
    ]
    profile = build_profile(rows)
    assert profile.messages == 3
    assert profile.hinglish_share >= 0.9
    block = render_profile(profile)
    assert "Hinglish" in block
    assert "late at night" in block
    assert "Short messages" in block


def test_english_only_stays_english():
    rows = [{"role": "user", "text": "please open the report and summarise it",
             "at": "2026-12-14T09:00:00"} for _ in range(4)]
    block = render_profile(build_profile(rows))
    assert "writes in English" in block
    assert "morning" in block


def test_only_his_own_words_are_learned():
    rows = [
        {"role": "user", "text": "installer keeps failing on the laptop",
         "at": "2026-12-14T20:00:00"},
        {"role": "assistant", "text": "installer failing is usually the antivirus",
         "at": "2026-12-14T20:01:00"},
    ]
    profile = build_profile(rows)
    assert profile.messages == 1
    assert "installer" in profile.common_words


def test_the_block_says_it_is_a_description_not_a_script():
    rows = [{"role": "user", "text": "open notepad", "at": "2026-12-14T20:00:00"}
            for _ in range(4)]
    block = render_profile(build_profile(rows))
    assert "never mention it" in block


def test_messages_are_stored_and_the_profile_is_rebuilt(tmp_path):
    store = _store(tmp_path)
    assert store.observe("user", "bhai chrome khol do", when=datetime(2026, 12, 14, 21, 0))
    assert store.observe("user", "kya scene hai aaj", when=datetime(2026, 12, 14, 21, 5))
    assert store.observe("user", "notepad kholo", when=datetime(2026, 12, 14, 21, 9))
    assert store.observe("user", "x") is False           # too short to be worth keeping
    block = store.system_block()
    assert "Hinglish" in block
    assert len(store.messages()) == 3


def test_recall_finds_what_he_said_before_about_the_same_thing(tmp_path):
    store = _store(tmp_path)
    store.observe("user", "the installer keeps failing on the laptop")
    store.observe("user", "remind me about the dentist on friday")
    store.observe("assistant", "I will remind you about the dentist")
    found = store.recall("why is the installer failing again", limit=2)
    assert found
    assert "installer" in found[0].casefold()


def test_recall_with_nothing_in_common_returns_nothing(tmp_path):
    store = _store(tmp_path)
    store.observe("user", "open notepad")
    assert store.recall("quantum chromodynamics", limit=2) == []
