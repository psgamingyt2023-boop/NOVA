"""A scheduled read: reads, summarises, and does nothing else."""

from __future__ import annotations

from pathlib import Path

import pytest

from ultron.autonomy import AutonomyActions, AutonomySettings, ReadJob
from ultron.autonomy.idle import IdleState, RunWindow


@pytest.fixture()
def rig(tmp_path: Path):
    docs = tmp_path / "Documents"
    docs.mkdir()
    (docs / "notes.txt").write_text("Monday: fix the installer\nTuesday: test on Windows\n", encoding="utf-8")
    (docs / "plan.md").write_text("# Plan\n\nShip when the gate holds.\n", encoding="utf-8")
    (docs / ".env").write_text("API_KEY=secret\n", encoding="utf-8")
    (docs / ".ssh").mkdir()
    (docs / ".ssh" / "id_rsa").write_text("KEY\n", encoding="utf-8")

    settings = AutonomySettings(tmp_path / "autonomy")
    settings.set_by_user(folders=[str(docs)])

    def build(idle_seconds: float, mode: str = "allowed"):
        settings.set_by_user(enabled=True, mode=mode)
        actions = AutonomyActions(tmp_path / "autonomy", settings=settings)
        window = RunWindow(settings, IdleState(tmp_path, source=lambda: idle_seconds))
        return actions, ReadJob(actions, window)

    return settings, docs, build


def test_it_reads_and_summarises_while_he_is_away(rig) -> None:
    settings, docs, build = rig
    actions, job = build(900)
    result = job.run(docs)

    assert result.ran is True
    assert sorted(result.read_files) == ["notes.txt", "plan.md"]
    assert "notes.txt" in result.summary
    assert Path(result.summary_path).exists()
    assert Path(result.summary_path).parent.name == "summaries"

    targets = [row["target"] for row in actions.log.entries()]
    assert any(target.endswith("notes.txt") for target in targets)
    assert not any("id_rsa" in target or ".env" in target for target in targets), "secrets are never touched, not even logged"


def test_the_switch_off_means_nothing_runs_and_nothing_is_logged(rig) -> None:
    settings, docs, build = rig
    actions, job = build(900)
    settings.set_by_user(enabled=False)
    before = len(actions.log.rows())

    result = job.run(docs)
    assert result.ran is False
    assert "switch is off" in result.reason
    assert len(actions.log.rows()) == before


def test_he_is_here_so_nothing_runs(rig) -> None:
    settings, docs, build = rig
    _, job = build(20)
    result = job.run(docs)
    assert result.ran is False
    assert "not while you are using the PC" in result.reason


def test_ask_first_mode_does_not_run_scheduled_reads(rig) -> None:
    settings, docs, build = rig
    _, job = build(900, mode="ask")
    result = job.run(docs)
    assert result.ran is False
    assert "allowed work only" in result.reason


def test_a_scheduled_write_is_refused(rig) -> None:
    settings, docs, build = rig
    actions, job = build(900)
    allowed, why = job.window.may_run(scheduled=True, kind="write")
    assert allowed is False
    assert "never act" in why

    from ultron.autonomy import Refused

    with pytest.raises(Refused):
        actions.write_text(docs / "quiet.txt", "x\n")


def test_a_big_file_is_named_but_not_opened(rig) -> None:
    settings, docs, build = rig
    (docs / "huge.txt").write_text("x" * 10, encoding="utf-8")
    actions, job = build(900)
    import ultron.autonomy.jobs as jobs_module

    original = jobs_module.MAX_FILE_BYTES
    jobs_module.MAX_FILE_BYTES = 5
    try:
        result = job.run(docs)
    finally:
        jobs_module.MAX_FILE_BYTES = original
    assert any("too large" in entry for entry in result.skipped)
    assert "huge.txt" not in result.read_files


def test_a_refused_folder_does_not_leave_the_row_saying_running(rig) -> None:
    """A refusal used to leave the control 'running' with a stop button and nothing to stop."""
    settings, docs, build = rig
    actions, job = build(900)
    outside = docs.parent / "Elsewhere"
    outside.mkdir()
    (outside / "x.txt").write_text("not his named folder\n", encoding="utf-8")

    result = job.run(outside)

    assert result.ran is False
    assert "outside the folders he named" in result.reason
    assert job.control.state.running is False
    assert "outside the folders he named" in job.control.state.stopped_by


def test_ask_first_mode_does_not_leave_the_row_saying_running(rig) -> None:
    settings, docs, build = rig
    actions, job = build(900, mode="ask")

    result = job.run(docs)

    assert result.ran is False
    assert job.control.state.running is False
    assert "allowed work only" in job.control.state.stopped_by


def test_a_crash_mid_run_does_not_leave_the_row_saying_running(rig) -> None:
    settings, docs, build = rig
    actions, job = build(900)

    def explode(_texts):
        raise RuntimeError("the summariser died")

    job.summariser = explode

    with pytest.raises(RuntimeError):
        job.run(docs)

    assert job.control.state.running is False
    assert job.control.state.stopped_by
