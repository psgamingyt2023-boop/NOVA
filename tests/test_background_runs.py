"""He asked for background work he can watch and stop.

NOVA takes a job, keeps working while he does something else, says what it is doing in
the same plain speech as the error line, answers "what are you doing" from the run
itself, and stops when he says stop. None of that may loosen the approval rules.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NOVA_SKIP_DEFERRED_STARTUP", "1")

from app.brain.contracts import Risk, ToolSpec
from app.brain.orchestrator import ToolRegistry
from app.core import undo
from app.core.file_tools import register_file_tools
from app.core.task_runner import (CANCELLED, Plan, PlanStore, Runner, Step,
                                  progress_sentence, status_answer, step_speech)


def _registry():
    registry = ToolRegistry()
    register_file_tools(registry)

    def fake_send(to: str = "", subject: str = "") -> str:
        return "sent"

    registry.register(ToolSpec(
        name="send_email", description="Send an email.", risk=Risk.SENSITIVE,
        validate=lambda args: args, handler=fake_send,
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


def _runner(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    store = PlanStore(tmp_path / "plans.sqlite3")
    runner = Runner(store, _registry(), audit=None, undo_store=undo.UndoStore(
        tmp_path / "undo.sqlite3"))
    return home, store, runner


def _two_moves(home):
    return [
        Step(index=0, tool="move_file",
             args={"source": str(home / "Downloads" / "a.pdf"),
                   "destination": str(home / "Documents" / "a.pdf")}),
        Step(index=1, tool="move_file",
             args={"source": str(home / "Downloads" / "b.pdf"),
                   "destination": str(home / "Documents" / "b.pdf")}),
    ]


# -- the words ------------------------------------------------------------
def test_a_step_reads_out_loud_as_what_it_does():
    step = Step(index=0, tool="move_file",
                args={"source": "C:/Users/x/Downloads/invoice.pdf",
                      "destination": "C:/Users/x/Documents/invoice.pdf"})
    assert step_speech(step) == "moving invoice.pdf to Documents"
    assert step_speech(Step(index=1, tool="send_email")) == "sending the email"
    # An unknown tool still says something rather than a raw identifier.
    assert step_speech(Step(index=2, tool="odd_tool")) == "odd tool"


def test_progress_and_status_come_from_the_run_not_from_memory():
    plan = Plan(plan_id="p1", goal="file the downloads",
                steps=[Step(index=0, tool="move_file",
                            args={"source": "a.pdf", "destination": "Documents"}),
                       Step(index=1, tool="move_file",
                            args={"source": "b.pdf", "destination": "Documents"})],
                status="running")
    plan.steps[0].status = "done"
    plan.created_at = 1000.0

    assert progress_sentence(plan) == "Step 2 of 2: moving b.pdf to Documents."
    answer = status_answer(plan, now=1000.0 + 185)
    assert answer.startswith("I am on step 2 of 2, moving b.pdf to Documents")
    assert "3 minutes" in answer

    plan.status = "finished"
    plan.steps[1].status = "done"
    assert progress_sentence(plan) == "Finished, 2 of 2 steps."
    assert status_answer(plan).startswith("That run is done, sir: 2 of 2 steps.")


def test_a_stopped_run_says_where_it_stopped():
    plan = Plan(plan_id="p2", goal="file the downloads",
                steps=[Step(index=0, tool="move_file"), Step(index=1, tool="move_file")],
                status=CANCELLED)
    plan.steps[0].status = "done"
    plan.steps[1].status = CANCELLED
    assert progress_sentence(plan) == "Stopped after 1 of 2 steps."
    assert status_answer(plan) == "I stopped that run after 1 of 2 steps."


# -- stopping actually stops ---------------------------------------------
def test_cancel_marks_the_steps_that_had_not_run(tmp_path, monkeypatch):
    home, store, runner = _runner(tmp_path, monkeypatch)
    plan = Plan(plan_id="plan-stop", goal="file the downloads", steps=_two_moves(home),
                status="running")
    plan.autonomous = True            # he approved the plan, so the moves run
    runner.start(plan)
    runner.run_next("plan-stop")                       # first step runs
    stopped = runner.cancel("plan-stop")

    assert stopped.status == CANCELLED
    assert [step.status for step in stopped.steps] == ["done", CANCELLED]
    # Nothing can pick the leftover step up again.
    assert stopped.next_step() is None
    again = runner.run_next("plan-stop")
    assert again.status == CANCELLED
    assert (home / "Downloads" / "b.pdf").exists()      # the second move never ran


def test_a_stopped_run_does_not_come_back_as_unfinished(tmp_path, monkeypatch):
    home, store, runner = _runner(tmp_path, monkeypatch)
    runner.start(Plan(plan_id="plan-gone", goal="file the downloads",
                      steps=_two_moves(home), status="running"))
    runner.cancel("plan-gone")
    assert store.unfinished() == []


# -- approvals are not loosened by any of it ------------------------------
def test_a_background_run_still_stops_for_a_send(tmp_path, monkeypatch):
    home, store, runner = _runner(tmp_path, monkeypatch)
    plan = Plan(plan_id="plan-send", goal="email the invoice", status="running",
                steps=[Step(index=0, tool="send_email", args={"to": "a@b.c"})])
    plan.autonomous = True                             # he approved the plan up front
    runner.start(plan)
    paused = runner.run_next("plan-send")
    assert paused.status == "paused"
    assert paused.steps[0].status == "needs_confirmation"


# -- the window ------------------------------------------------------------
def _window():
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication

    from app.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    QStandardPaths.setTestModeEnabled(True)
    window = MainWindow()
    # Let the window's own startup run first, so a test's plan is not mistaken for a
    # leftover from a previous session.
    window.show()
    app.processEvents()
    return app, window


def test_the_front_screen_shows_the_run_and_offers_a_stop(tmp_path, monkeypatch):
    app, window = _window()
    try:
        home = _home(tmp_path, monkeypatch)
        plan = Plan(plan_id="plan-ui", goal="file the downloads", steps=_two_moves(home),
                    status="running")
        window.plan_store.save(plan)
        window._task_plan = plan

        window._say_run_progress(plan)
        app.processEvents()
        assert window.overview_last.text() == "Step 1 of 2: moving a.pdf to Documents."
        assert window.home_stop.isVisibleTo(window)
        assert "RUNNING NOW" in window.jobs_tab.live_label.text()
        assert not window.jobs_tab.stop_live_button.isHidden()

        # What it is doing, answered from the run.
        window._answer_whats_running()
        said = window.chat_history[-1]["content"]
        assert "step 1 of 2" in said

        # Stop actually stops, and the screen goes back to having no stop button.
        window.cancel_run()
        app.processEvents()
        assert window.plan_store.load("plan-ui").status == CANCELLED
        assert window.home_stop.isVisible() is False
        assert "Nothing running" in window.jobs_tab.live_label.text()
    finally:
        window.close()
        app.processEvents()


def test_a_status_question_is_answered_without_asking_the_model(tmp_path, monkeypatch):
    app, window = _window()
    try:
        home = _home(tmp_path, monkeypatch)
        plan = Plan(plan_id="plan-ask", goal="file the downloads",
                    steps=_two_moves(home), status="running")
        window.plan_store.save(plan)
        window._task_plan = plan
        window.ai_worker = None
        window.chat_history = []
        window.chat_input.setText("what are you doing")
        window.send_chat()
        app.processEvents()
        # No model was asked, and the answer came from the run itself.
        assert window.ai_worker is None
        assert "step 1 of 2" in window.chat_history[-1]["content"]
        assert "step 1 of 2" in window.chat_view.toPlainText()
    finally:
        window.close()
        app.processEvents()


def test_a_run_left_over_from_last_time_does_not_block_the_job_timer(tmp_path, monkeypatch):
    app, window = _window()
    try:
        home = _home(tmp_path, monkeypatch)
        window.plan_store.save(Plan(plan_id="plan-old", goal="file the downloads",
                                    steps=_two_moves(home), status="running"))
        window._note_unfinished_run()
        app.processEvents()
        # It is offered as something to carry on with, not claimed as live work.
        assert window._task_plan is None
        assert window.plan_store.load("plan-old").status == "paused"
        assert window.home_stop.isVisible() is False
        assert "Say resume" in window.chat_view.toPlainText()
    finally:
        window.close()
        app.processEvents()
