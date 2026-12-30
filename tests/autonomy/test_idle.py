"""When NOVA may work: only while he is away, and never by guessing.

None of this is wired into a loop yet. The tests exist so the rule is settled
before anything calls it, and so an unknown idle state can never read as "away".
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from ultron.autonomy import AutonomySettings
from ultron.autonomy.idle import AWAY_AFTER_SECONDS, HEARTBEAT_STALE_SECONDS, IdleState, RunWindow


def test_idle_seconds_come_from_the_source(tmp_path: Path) -> None:
    assert IdleState(tmp_path, source=lambda: 900).is_away() is True
    assert IdleState(tmp_path, source=lambda: 30).is_away() is False


def test_an_unknown_idle_state_is_never_away(tmp_path: Path) -> None:
    idle = IdleState(tmp_path, source=lambda: None)
    assert idle.is_away() is False
    assert "cannot tell" in idle.describe()


def test_no_heartbeat_means_unknown_not_away(tmp_path: Path) -> None:
    idle = IdleState(tmp_path)  # no source, no heartbeat file
    assert idle.seconds_idle() is None
    assert idle.is_away() is False


def test_a_fresh_heartbeat_means_he_is_here(tmp_path: Path) -> None:
    idle = IdleState(tmp_path)
    idle.touch()
    assert idle.is_away() is False
    assert idle.seconds_idle() is not None


def test_a_long_stale_heartbeat_means_away(tmp_path: Path) -> None:
    idle = IdleState(tmp_path)
    path = idle.heartbeat_path()
    assert path is not None
    path.write_text(str(time.time() - (HEARTBEAT_STALE_SECONDS + AWAY_AFTER_SECONDS + 60)), encoding="utf-8")
    assert idle.is_away() is True


def _settings(tmp_path: Path, **over) -> AutonomySettings:
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    made = AutonomySettings(tmp_path / "autonomy")
    made.set_by_user(folders=[str(docs)], **over)
    return made


def test_the_window_is_shut_when_the_switch_is_off(tmp_path: Path) -> None:
    window = RunWindow(_settings(tmp_path), IdleState(tmp_path, source=lambda: 900))
    allowed, why = window.may_run()
    assert allowed is False
    assert "switch is off" in why


def test_it_does_not_work_while_he_is_here(tmp_path: Path) -> None:
    settings = _settings(tmp_path, enabled=True, mode="allowed")
    window = RunWindow(settings, IdleState(tmp_path, source=lambda: 20))
    allowed, why = window.may_run()
    assert allowed is False
    assert "not while you are using the PC" in why


def test_it_works_when_he_is_away(tmp_path: Path) -> None:
    settings = _settings(tmp_path, enabled=True, mode="allowed")
    window = RunWindow(settings, IdleState(tmp_path, source=lambda: 900))
    allowed, why = window.may_run()
    assert allowed is True
    assert why == "you are away"


def test_scheduled_work_may_read_but_not_act(tmp_path: Path) -> None:
    settings = _settings(tmp_path, enabled=True, mode="allowed")
    away = RunWindow(settings, IdleState(tmp_path, source=lambda: 900))
    assert away.may_run(scheduled=True, kind="read")[0] is True

    allowed, why = away.may_run(scheduled=True, kind="write")
    assert allowed is False
    assert "never act" in why


def test_scheduled_work_waits_while_he_is_here(tmp_path: Path) -> None:
    """A scheduled job is unattended work, and unattended work does not run at his desk."""
    settings = _settings(tmp_path, enabled=True, mode="allowed")
    here = RunWindow(settings, IdleState(tmp_path, source=lambda: 20))
    allowed, why = here.may_run(scheduled=True, kind="read")
    assert allowed is False
    assert "not while you are using the PC" in why


def test_scheduled_work_still_needs_the_switch(tmp_path: Path) -> None:
    window = RunWindow(_settings(tmp_path), IdleState(tmp_path, source=lambda: 900))
    allowed, why = window.may_run(scheduled=True, kind="read")
    assert allowed is False
    assert "switch is off" in why
