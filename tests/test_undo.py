"""Undo: every file step leaves a way back, and screen steps say so honestly."""
from pathlib import Path

import pytest

from app.core import undo
from app.core.task_runner import Plan, PlanStore, Runner, Step


def _registry():
    from app.core.file_tools import register_file_tools
    from app.brain.orchestrator import ToolRegistry

    registry = ToolRegistry()
    register_file_tools(registry)
    return registry


def test_a_move_leaves_a_way_back(tmp_path):
    record = undo.record_for_step("plan-1", 0, "move_file",
                                  {"source": "~/a/x.txt", "destination": "~/b/x.txt"})
    assert record.kind == undo.MOVE_BACK
    assert record.payload == {"source": "~/b/x.txt", "destination": "~/a/x.txt"}
    assert "move it back" in record.label


def test_a_copy_and_a_new_folder_leave_a_removal(tmp_path):
    copy = undo.record_for_step("plan-1", 1, "copy_file",
                                {"source": "~/a.txt", "destination": "~/b/a.txt"})
    assert copy.kind == undo.REMOVE
    assert copy.payload["path"] == "~/b/a.txt"
    folder = undo.record_for_step("plan-1", 2, "make_folder", {"path": "~/new"})
    assert folder.payload == {"path": "~/new", "only_if_empty": True}


def test_a_screen_step_has_no_undo_and_does_not_pretend(tmp_path):
    assert undo.record_for_step("plan-1", 3, "type_text", {"text": "hello"}) is None
    assert undo.record_for_step("plan-1", 4, "click_screen", {"x": 1, "y": 2}) is None


def test_a_move_is_really_put_back(tmp_path):
    source = tmp_path / "in" / "x.txt"
    source.parent.mkdir()
    source.write_text("hello", encoding="utf-8")
    moved = tmp_path / "out" / "x.txt"
    moved.parent.mkdir()
    source.rename(moved)

    record = undo.record_for_step("plan-1", 0, "move_file",
                                  {"source": str(source), "destination": str(moved)})
    message = undo.apply_record(record)
    assert source.read_text(encoding="utf-8") == "hello"
    assert not moved.exists()
    assert "Moved it back" in message


def test_undo_never_overwrites_something_in_the_way(tmp_path):
    moved = tmp_path / "out" / "x.txt"
    moved.parent.mkdir()
    moved.write_text("new", encoding="utf-8")
    blocked = tmp_path / "in" / "x.txt"
    blocked.parent.mkdir()
    blocked.write_text("already here", encoding="utf-8")

    record = undo.record_for_step("plan-1", 0, "move_file",
                                  {"source": str(blocked), "destination": str(moved)})
    with pytest.raises(undo.UndoError):
        undo.apply_record(record)
    assert blocked.read_text(encoding="utf-8") == "already here"


def test_a_folder_that_is_no_longer_empty_is_left_alone(tmp_path):
    folder = tmp_path / "new"
    folder.mkdir()
    (folder / "later.txt").write_text("x", encoding="utf-8")
    record = undo.record_for_step("plan-1", 0, "make_folder", {"path": str(folder)})
    with pytest.raises(undo.UndoError):
        undo.apply_record(record)
    assert folder.exists()


def _plan(tmp_path, tool, args):
    store = PlanStore(tmp_path / "plans.sqlite3")
    plan = Plan(plan_id="plan-" + tool, goal="do a thing",
                steps=[Step(index=0, tool=tool, args=args)])
    return store, plan


def test_the_runner_records_and_takes_back_a_real_move(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    (home / "Downloads" / "invoice.pdf").write_text("pdf", encoding="utf-8")
    (home / "Documents").mkdir()
    monkeypatch.setattr("app.core.file_tools.home_root", lambda: home)

    store, plan = _plan(tmp_path, "move_file",
                        {"source": str(home / "Downloads" / "invoice.pdf"),
                         "destination": str(home / "Documents" / "invoice.pdf")})
    runner = Runner(store, _registry(), undo_store=undo.UndoStore(tmp_path / "undo.db"),
                    on_confirm=lambda event: True)
    runner.start(plan)
    plan = runner.run(plan.plan_id)
    assert plan.steps[0].status == "done"
    assert (home / "Documents" / "invoice.pdf").exists()
    assert [record.index for record in runner.pending_undo(plan.plan_id)] == [0]

    message, record = runner.undo_last(plan.plan_id)
    assert record is not None
    assert (home / "Downloads" / "invoice.pdf").exists()
    assert not (home / "Documents" / "invoice.pdf").exists()
    assert "Moved it back" in message
    assert runner.pending_undo(plan.plan_id) == []


def test_a_run_with_nothing_to_undo_says_so(tmp_path):
    store, plan = _plan(tmp_path, "make_folder", {"path": str(tmp_path / "made")})
    runner = Runner(store, _registry(), undo_store=undo.UndoStore(tmp_path / "undo.db"),
                    on_confirm=lambda event: True)
    message, record = runner.undo_last("plan-that-never-ran")
    assert record is None
    assert "Nothing to undo" in message


def test_a_blocked_undo_changes_nothing_and_says_why(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    (home / "Documents").mkdir()
    (home / "Downloads" / "a.pdf").write_text("a", encoding="utf-8")
    monkeypatch.setattr("app.core.file_tools.home_root", lambda: home)

    store, plan = _plan(tmp_path, "move_file",
                        {"source": str(home / "Downloads" / "a.pdf"),
                         "destination": str(home / "Documents" / "a.pdf")})
    runner = Runner(store, _registry(), undo_store=undo.UndoStore(tmp_path / "undo.db"),
                    on_confirm=lambda event: True)
    runner.start(plan)
    runner.run(plan.plan_id)
    # Something else now sits where the file came from.
    (home / "Downloads" / "a.pdf").write_text("different", encoding="utf-8")

    message, record = runner.undo_last(plan.plan_id)
    assert record is None
    assert "already there" in message
    assert (home / "Downloads" / "a.pdf").read_text(encoding="utf-8") == "different"
    assert (home / "Documents" / "a.pdf").exists()


def test_the_run_view_offers_one_click_undo(tmp_path):
    from app.ui.task_panel import TaskPanel

    store, plan = _plan(tmp_path, "make_folder", {"path": str(tmp_path / "new")})
    store.save(plan)
    record = undo.record_for_step(plan.plan_id, 0, "make_folder",
                                  {"path": str(tmp_path / "new")})
    store_of_undo = undo.UndoStore(tmp_path / "undo.db")
    store_of_undo.save(record)

    class FakeRunner:
        def __init__(self):
            self.store = store

        def pending_undo(self, plan_id):
            return store_of_undo.for_plan(plan_id)

        def undo_last(self, plan_id):
            store_of_undo.mark_done(record.undo_id)
            return ("Removed the folder " + str(tmp_path / "new"), record)

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    panel = TaskPanel(runner_factory=lambda: FakeRunner())
    try:
        panel.set_runs([plan])
        panel.plan_id = plan.plan_id
        panel.refresh()
        assert panel.undo_button.isVisibleTo(panel) is True
        assert "remove the new folder" in panel.undo_button.toolTip()
        assert panel.undo_last() is record
    finally:
        panel.deleteLater()
        app.processEvents()
