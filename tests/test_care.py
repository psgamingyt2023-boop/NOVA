"""One short line, never the same one twice, and it stops when told."""
from datetime import datetime, timedelta

import pytest

from app.core.care import CareEngine, MAX_LINE_CHARS
from app.core.personal_memory import PersonalMemory


@pytest.fixture()
def store(tmp_path):
    return PersonalMemory(tmp_path / "personal.sqlite3")


def test_off_means_silence(store):
    engine = CareEngine(store, mode="off", clock=lambda: datetime(2026, 12, 13, 2, 0))
    assert engine.due(session_started=datetime(2026, 12, 12, 20, 0)) is None


def test_a_long_session_gets_one_short_line(store):
    engine = CareEngine(store, mode="rarely", clock=lambda: datetime(2026, 12, 12, 20, 0))
    line = engine.due(session_started=datetime(2026, 12, 12, 16, 0))
    assert line
    assert len(line) <= MAX_LINE_CHARS
    assert line.endswith(".")


def test_a_short_session_gets_nothing(store):
    engine = CareEngine(store, mode="rarely", clock=lambda: datetime(2026, 12, 12, 20, 0))
    assert engine.due(session_started=datetime(2026, 12, 12, 19, 0)) is None


def test_late_at_night_it_says_so_once(store):
    engine = CareEngine(store, mode="rarely", clock=lambda: datetime(2026, 12, 13, 2, 0))
    line = engine.due(session_started=datetime(2026, 12, 12, 23, 0))
    assert line
    engine.mark_shown(line)
    engine._clock = lambda: datetime(2026, 12, 13, 2, 5)
    assert engine.due(session_started=datetime(2026, 12, 12, 23, 0)) is None


def test_it_never_repeats_a_line(store):
    engine = CareEngine(store, mode="normal", clock=lambda: datetime(2026, 12, 13, 2, 0))
    seen = []
    for step in range(12):
        engine._clock = lambda step=step: datetime(2026, 12, 13, 2, 0) + timedelta(hours=step * 3)
        line = engine.due(session_started=datetime(2026, 12, 12, 20, 0))
        if line is None:
            break
        seen.append(line)
        engine.mark_shown(line)
    assert len(seen) == len(set(seen))
    assert seen, "at least one line should have been said"


def test_it_does_not_lecture_or_claim_to_know_how_he_feels(store):
    engine = CareEngine(store, mode="normal", clock=lambda: datetime(2026, 12, 13, 2, 0))
    for _ in range(3):
        line = engine.due(session_started=datetime(2026, 12, 12, 20, 0))
        if not line:
            break
        lowered = line.lower()
        assert "you feel" not in lowered
        assert "health" not in lowered
        assert "should" not in lowered
        assert "!" not in lowered
        engine.mark_shown(line)


def test_a_broken_store_does_not_crash_the_tick(store, monkeypatch):
    engine = CareEngine(store, mode="normal", clock=lambda: datetime(2026, 12, 13, 2, 0))

    def boom():
        raise RuntimeError("database gone")

    monkeypatch.setattr(store, "care_seen", boom)
    assert engine.due(session_started=datetime(2026, 12, 12, 20, 0)) is None
