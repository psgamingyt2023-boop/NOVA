"""The stop button, and the stop when he sits down mid-run."""

from __future__ import annotations

from pathlib import Path

import pytest

from ultron.autonomy import AutonomyActions, AutonomySettings, ReadJob
from ultron.autonomy.control import StopControl
from ultron.autonomy.idle import IdleState, RunWindow


class FlippingIdle(IdleState):
    """Away for the first N checks, then he is back."""

    def __init__(self, away_checks: int) -> None:
        super().__init__(source=lambda: 900)
        self.away_checks = away_checks
        self.checks = 0

    def is_away(self, threshold: float = 300) -> bool:
        self.checks += 1
        return self.checks <= self.away_checks


@pytest.fixture()
def rig(tmp_path: Path):
    docs = tmp_path / "Documents"
    docs.mkdir()
    for i in range(8):
        (docs / f"note-{i}.txt").write_text(f"line {i}\n", encoding="utf-8")
    settings = AutonomySettings(tmp_path / "autonomy")
    settings.set_by_user(folders=[str(docs)], enabled=True, mode="allowed")

    def build(idle=None, control=None):
        actions = AutonomyActions(tmp_path / "autonomy", settings=settings)
        window = RunWindow(settings, idle or IdleState(tmp_path, source=lambda: 900))
        return actions, ReadJob(actions, window, control=control or StopControl())

    return settings, docs, build


def test_the_stop_button_halts_the_run_between_files(rig) -> None:
    settings, docs, build = rig
    control = StopControl()
    actions, job = build(control=control)

    # Stop after the second file is opened, as a press from the tray would.
    original_read = actions.read_text
    reads = {"n": 0}

    def read_and_press(path, **kwargs):
        reads["n"] += 1
        if reads["n"] == 2:
            control.press("you pressed stop")
        return original_read(path, **kwargs)

    actions.read_text = read_and_press  # type: ignore[method-assign]
    result = job.run(docs)

    assert result.ran is False
    assert result.reason.startswith("stopped")
    assert reads["n"] <= 3, f"it kept reading after the stop: {reads['n']} files"
    assert control.state.running is False


def test_it_stops_when_he_sits_down_mid_run(rig) -> None:
    settings, docs, build = rig
    idle = FlippingIdle(away_checks=3)  # away for the gate check and a couple of files
    control = StopControl()
    actions, job = build(idle=idle, control=control)

    result = job.run(docs)
    assert result.ran is False
    assert "you came back to the PC" in result.reason


def test_a_finished_run_leaves_the_state_clean(rig) -> None:
    settings, docs, build = rig
    control = StopControl()
    actions, job = build(control=control)
    result = job.run(docs)

    assert result.ran is True
    assert control.state.running is False
    assert control.state.stopped_by == ""
    assert control.should_stop() is False


def test_the_next_run_starts_without_the_old_stop(rig) -> None:
    settings, docs, build = rig
    control = StopControl()
    actions, job = build(control=control)
    control.press("you pressed stop")

    result = job.run(docs)
    assert result.ran is True, "a stop from an earlier run must not block the next one"
