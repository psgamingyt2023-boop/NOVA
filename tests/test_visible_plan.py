"""The plan he watches: steps listed as they run, and a failure in plain words."""
from app.core.task_runner import plain_failure


def test_a_missing_file_reads_as_a_missing_file():
    text = plain_failure("FileNotFoundError: [Errno 2] No such file or directory: 'x'")
    assert text == "the file or folder was not there"


def test_a_screen_step_that_changed_nothing_says_so():
    text = plain_failure("StepVerificationFailed: The screen did not change")
    assert "nothing changed on screen" in text


def test_windows_refusing_permission_reads_plainly():
    assert plain_failure("PermissionError: [WinError 5] Access is denied") == \
        "Windows would not allow it"


def test_an_unknown_error_still_gives_a_sentence():
    text = plain_failure("RuntimeError: the calendar file was empty")
    assert text == "the calendar file was empty"
    assert plain_failure("") == "it failed, and no reason was recorded"


def test_the_run_view_shows_the_failure_above_the_detail(tmp_path):
    from PySide6.QtWidgets import QApplication

    from app.core.task_runner import Plan, PlanStore, Step
    from app.ui.task_panel import TaskPanel

    app = QApplication.instance() or QApplication([])
    store = PlanStore(tmp_path / "plans.sqlite3")
    plan = Plan(plan_id="plan-vis", goal="file the invoices", steps=[
        Step(index=0, tool="list_folder", args={"path": "~"}, status="done",
             result="3 files"),
        Step(index=1, tool="move_file", args={"source": "~/a", "destination": "~/b"},
             status="failed", error="FileNotFoundError: [Errno 2] no such file",
             note="Put back: Moved it back to /home/a")])
    store.save(plan)

    class FakeRunner:
        def __init__(self):
            self.store = store

        def pending_undo(self, plan_id):
            return []

    panel = TaskPanel(runner_factory=lambda: FakeRunner())
    try:
        panel.set_runs([plan])
        panel.plan_id = plan.plan_id
        panel.refresh()
        shown = panel.steps.toPlainText()
        assert "Stopped at step 2: the file or folder was not there." in shown
        assert "put back what it touched" in shown
        assert "list_folder" in shown and "move_file" in shown
    finally:
        panel.deleteLater()
        app.processEvents()
