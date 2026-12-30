"""A fired timer with the switch off does nothing, even though it fired."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from ultron.autonomy import AutonomyActions, AutonomySettings, ReadJob, Scheduler
from ultron.autonomy.idle import IdleState, RunWindow
from ultron.autonomy.log import ActionLogError
from ultron.autonomy.scheduler import Scheduler as SchedulerClass
from ultron.autonomy.settings import autonomous_run


@pytest.fixture()
def rig(tmp_path: Path):
    docs = tmp_path / "Documents"
    docs.mkdir()
    (docs / "a.txt").write_text("alpha\n", encoding="utf-8")
    (docs / "b.txt").write_text("beta\n", encoding="utf-8")
    settings = AutonomySettings(tmp_path / "autonomy")
    settings.set_by_user(folders=[str(docs)], enabled=True, mode="allowed")

    def build(idle: float = 900):
        actions = AutonomyActions(tmp_path / "autonomy", settings=settings)
        job = ReadJob(actions, RunWindow(settings, IdleState(tmp_path, source=lambda: idle)))
        return actions, Scheduler(job)

    return settings, docs, build


def test_a_fire_with_the_switch_off_does_nothing(rig) -> None:
    settings, docs, build = rig
    actions, scheduler = build()
    scheduler.add(docs, every_minutes=60)
    settings.set_by_user(enabled=False)

    before = len(actions.log.rows())
    results = scheduler.fire()
    assert results and results[0]["ran"] is False
    assert "switch is off" in results[0]["reason"]
    assert len(actions.log.rows()) == before, "a refused fire must not write anything"


def test_a_fire_while_he_is_here_does_nothing(rig) -> None:
    settings, docs, build = rig
    _, scheduler = build(idle=15)
    scheduler.add(docs, every_minutes=60)
    results = scheduler.fire()
    assert results and results[0]["ran"] is False
    assert "not while you are using the PC" in results[0]["reason"]


def test_a_due_schedule_runs_and_is_not_due_again(rig) -> None:
    settings, docs, build = rig
    actions, scheduler = build()
    scheduler.add(docs, every_minutes=60)

    results = scheduler.fire()
    assert results and results[0]["ran"] is True
    assert Path(results[0]["summary_path"]).exists()
    assert scheduler.fire() == []


def test_autonomy_cannot_schedule_its_own_work(rig) -> None:
    settings, docs, build = rig
    _, scheduler = build()
    with autonomous_run():
        with pytest.raises(ActionLogError, match="own work"):
            scheduler.add(docs, every_minutes=60)


def test_the_scheduler_can_only_reach_job_run() -> None:
    """If the scheduler ever gains another way to act, this fails."""
    import textwrap

    tree = ast.parse(textwrap.dedent(inspect.getsource(SchedulerClass)))
    reached = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            owner = node.func.value
            if isinstance(owner, ast.Attribute) and getattr(owner.value, "id", "") == "self" and owner.attr == "job":
                reached.add(node.func.attr)
    assert reached == {"run"}, reached


def test_the_timer_thread_starts_and_is_a_daemon(tmp_path: Path, monkeypatch) -> None:
    """The timer exists on the server, one thread, and never holds the app open."""
    import threading

    monkeypatch.setenv("NOVA_AUTONOMY_DIR", str(tmp_path / "autonomy"))
    from ultron.server import app as server_app

    before = {t.name for t in threading.enumerate()}
    server_app._start_autonomy_timer()
    after = [t for t in threading.enumerate() if t.name == "nova-autonomy-timer" and t.name not in before]
    assert after, "no timer thread was started"
    assert after[0].daemon is True
