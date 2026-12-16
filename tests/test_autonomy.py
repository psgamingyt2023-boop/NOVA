"""One approval at the start, then the plan runs; his calls still stop it."""
from pathlib import Path

from app.brain.contracts import Risk
from app.brain.orchestrator import ToolRegistry
from app.core import undo
from app.core.file_tools import register_file_tools
from app.core.task_runner import Plan, PlanStore, Runner, Step
from app.brain.contracts import ToolSpec


def _registry():
    registry = ToolRegistry()
    register_file_tools(registry)

    def fake_send(to: str = "", subject: str = "") -> str:
        return "sent"

    registry.register(ToolSpec(
        name="send_email",
        description="Send an email to someone.",
        risk=Risk.SENSITIVE,
        validate=lambda args: args,
        handler=fake_send,
        parameters={"type": "object", "properties": {"to": {"type": "string"}}}))
    return registry


def _home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    (home / "Documents").mkdir()
    (home / "Downloads" / "a.pdf").write_text("a", encoding="utf-8")
    (home / "Downloads" / "b.pdf").write_text("b", encoding="utf-8")
    monkeypatch.setattr("app.core.file_tools.home_root", lambda: home)
    return home


def _plan(tmp_path, steps):
    store = PlanStore(tmp_path / "plans.sqlite3")
    plan = Plan(plan_id="plan-auto", goal="file the downloads", steps=steps)
    return store, plan


def test_an_approved_plan_does_not_stop_at_each_step(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    steps = [
        Step(index=0, tool="make_folder", args={"path": str(home / "Filed")}),
        Step(index=1, tool="move_file",
             args={"source": str(home / "Downloads" / "a.pdf"),
                   "destination": str(home / "Filed" / "a.pdf")}),
    ]
    store, plan = _plan(tmp_path, steps)
    plan.autonomous = True

    asked = []

    def confirm(event):
        asked.append(event)
        return True

    runner = Runner(store, _registry(), undo_store=undo.UndoStore(tmp_path / "undo.db"),
                    on_confirm=confirm)
    runner.start(plan)
    plan = runner.run(plan.plan_id)

    assert asked == [], "a routine step asked for approval inside an approved plan"
    assert plan.status == "finished"
    assert (home / "Filed" / "a.pdf").exists()
    assert len(runner.pending_undo(plan.plan_id)) == 2


def test_without_the_approval_each_step_still_asks(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    store, plan = _plan(tmp_path, [
        Step(index=0, tool="move_file",
             args={"source": str(home / "Downloads" / "b.pdf"),
                   "destination": str(home / "Documents" / "b.pdf")})])
    asked = []

    def confirm(event):
        asked.append(event)
        return True

    runner = Runner(store, _registry(), undo_store=undo.UndoStore(tmp_path / "undo.db"),
                    on_confirm=confirm)
    runner.start(plan)
    runner.run(plan.plan_id)
    assert len(asked) == 1


def test_sending_to_someone_still_stops_inside_an_approved_plan(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    store, plan = _plan(tmp_path, [
        Step(index=0, tool="send_email", args={"to": "someone@example.com"})])
    plan.autonomous = True
    asked = []

    def confirm(event):
        asked.append(event)
        return True

    runner = Runner(store, _registry(), undo_store=undo.UndoStore(tmp_path / "undo.db"),
                    on_confirm=confirm)
    runner.start(plan)
    runner.run(plan.plan_id)
    assert len(asked) == 1, "a send went out without asking, even with the plan approved"


def test_a_declined_always_ask_step_leaves_the_plan_waiting(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch)
    store, plan = _plan(tmp_path, [
        Step(index=0, tool="send_email", args={"to": "someone@example.com"})])
    plan.autonomous = True
    runner = Runner(store, _registry(), undo_store=undo.UndoStore(tmp_path / "undo.db"),
                    on_confirm=lambda event: False)
    runner.start(plan)
    plan = runner.run(plan.plan_id)
    assert plan.steps[0].status == "needs_confirmation"
    assert plan.status == "paused"


def test_a_failed_step_puts_back_what_it_touched(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    # The state a move would have left behind: gone from Downloads, sitting in
    # Documents, so putting it back is a real operation rather than a no-op.
    moved = home / "Documents" / "a.pdf"
    (home / "Downloads" / "a.pdf").rename(moved)
    store, plan = _plan(tmp_path, [
        Step(index=0, tool="move_file",
             args={"source": str(home / "Downloads" / "a.pdf"),
                   "destination": str(moved)})])
    undo_store = undo.UndoStore(tmp_path / "undo.db")
    record = undo.record_for_step(plan.plan_id, 0, "move_file",
                                  {"source": str(home / "Downloads" / "a.pdf"),
                                   "destination": str(moved)})
    undo_store.save(record)
    runner = Runner(store, _registry(), undo_store=undo_store)

    message = runner._roll_back(plan, plan.steps[0])
    assert (home / "Downloads" / "a.pdf").exists()
    assert not moved.exists()
    assert "Moved it back" in message
    assert runner.pending_undo(plan.plan_id) == []


def test_the_approval_survives_a_restart(tmp_path):
    store = PlanStore(tmp_path / "plans.sqlite3")
    plan = Plan(plan_id="plan-keep", goal="g", steps=[Step(index=0, tool="list_folder",
                                                           args={"path": "~"})])
    plan.autonomous = True
    store.save(plan)
    assert store.load("plan-keep").autonomous is True
