"""The Tasks view: one run at a time, every step with its own status.

This is the window onto the runner. A run shows its numbered steps, the tool each
one uses, and a status that is the runner's own status, not a spinner: pending,
running, done, failed, or waiting for his yes. A failed step keeps its error and
offers one button, "Try this step again"; "What NOVA did" lists every step with
what it actually returned.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QTextEdit, QVBoxLayout, QWidget)

STATUS_COLOURS = {
    "pending": "#8CB9E8",
    "running": "#FBBF24",
    "done": "#4ADE80",
    "failed": "#F87171",
    "needs_confirmation": "#FBBF24",
    "paused": "#F87171",
    "finished": "#4ADE80",
}


class TaskPanel(QWidget):
    """A list of runs on the left, the selected run's steps on the right."""

    def __init__(self, runner_factory=None, parent=None):
        super().__init__(parent)
        self.runner_factory = runner_factory
        self.plan_id = ""
        layout = QVBoxLayout(self)
        heading = QLabel("TASKS")
        heading.setObjectName("heading")
        layout.addWidget(heading)

        hint = QLabel("Say \"run\" and a goal, or type /run <goal>. NOVA writes the steps "
                      "first, then runs them one at a time.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        body = QHBoxLayout()
        self.runs = QListWidget()
        self.runs.setMaximumWidth(260)
        # A long goal must wrap inside the list instead of running off the edge.
        self.runs.setWordWrap(True)
        self.runs.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Nothing to list yet, so nothing is shown: the words on the right say what to
        # do instead of an empty frame saying nothing.
        self.runs.setVisible(False)
        self.runs.currentItemChanged.connect(self._on_run_selected)
        body.addWidget(self.runs)
        right = QVBoxLayout()
        self.steps = QTextEdit()
        self.steps.setReadOnly(True)
        # An empty box with no words in it reads as broken. This is what the page says
        # before the first run.
        self.steps.setPlaceholderText('No runs yet. Say "run" and a goal.')
        right.addWidget(self.steps, 1)
        controls = QHBoxLayout()
        self.retry_button = QPushButton("Try this step again")
        self.retry_button.setVisible(False)
        self.retry_button.clicked.connect(self.retry_failed)
        controls.addWidget(self.retry_button)
        self.undo_button = QPushButton("Undo last step")
        self.undo_button.setToolTip(
            "Takes back the newest step of this run that changed a file: a move, a "
            "copy, or a new folder.")
        self.undo_button.clicked.connect(self.undo_last)
        controls.addWidget(self.undo_button)
        self.what_button = QPushButton("What NOVA did")
        self.what_button.clicked.connect(self.show_history)
        controls.addWidget(self.what_button)
        controls.addStretch()
        right.addLayout(controls)
        body.addLayout(right, 1)
        layout.addLayout(body, 1)

    # -- data --------------------------------------------------------------
    def set_runs(self, plans):
        current = self.plan_id
        self.runs.clear()
        for plan in plans:
            item = QListWidgetItem("%s · %s" % (plan.status, plan.goal[:60]))
            item.setData(Qt.ItemDataRole.UserRole, plan.plan_id)
            self.runs.addItem(item)
            if plan.plan_id == current:
                self.runs.setCurrentItem(item)
        # An empty list with a frame around it reads as broken, so before the first
        # run the list is not shown at all and the words on the right explain what to do.
        self.runs.setVisible(self.runs.count() > 0)
        if self.runs.currentItem() is None and self.runs.count():
            self.runs.setCurrentRow(0)

    def _on_run_selected(self, item, _previous=None):
        if item is None:
            return
        self.plan_id = item.data(Qt.ItemDataRole.UserRole)
        self.refresh()

    def refresh(self):
        if not self.plan_id or self.runner_factory is None:
            return
        runner = self.runner_factory()
        plan = runner.store.load(self.plan_id)
        if plan is None:
            return
        from app.core.task_runner import plain_failure

        lines = ["Goal: " + plan.goal, "Status: " + plan.status, ""]
        failed_steps = [step for step in plan.steps if step.status == "failed"]
        if failed_steps:
            first = failed_steps[0]
            lines.append(
                '<span style="color:#F87171">Stopped at step %d: %s.</span>'
                % (first.index + 1, plain_failure(first.error)))
            if len(failed_steps) == 1 and first.note.startswith("Put back:"):
                lines.append('<span style="color:#4ADE80">It put back what it touched: '
                             '%s</span>' % first.note[9:].strip())
            lines.append("")
        for step in plan.steps:
            colour = STATUS_COLOURS.get(step.status, "#8CB9E8")
            lines.append('<span style="color:%s">[%s]</span> %s' %
                         (colour, step.status.upper(), step.describe()))
            if step.why:
                lines.append("&nbsp;&nbsp;&nbsp;&nbsp;why: " + step.why)
            if step.result:
                lines.append("&nbsp;&nbsp;&nbsp;&nbsp;→ " + step.result[:400])
            if step.error:
                lines.append('<span style="color:#F87171">&nbsp;&nbsp;&nbsp;&nbsp;error: %s'
                             '</span>' % step.error[:400])
            if step.attempts > 1:
                lines.append("&nbsp;&nbsp;&nbsp;&nbsp;attempts: %d" % step.attempts)
        self.steps.setHtml("<br>".join(lines))
        pending = runner.pending_undo(self.plan_id) if hasattr(runner, "pending_undo") else []
        self.undo_button.setVisible(bool(pending))
        self.undo_button.setEnabled(bool(pending))
        if pending:
            self.undo_button.setToolTip("Undo " + pending[0].label)
        failed = [step for step in plan.steps if step.status == "failed"]
        self.retry_button.setVisible(bool(failed))
        self.retry_button.setProperty("step_index", failed[0].index if failed else -1)

    def undo_last(self):
        """One click takes back the newest step that left a way back."""
        if self.runner_factory is None or not self.plan_id:
            return None
        message, record = self.runner_factory().undo_last(self.plan_id)
        self.refresh()
        if record is None:
            self.undo_button.setText("Undo last step")
            QMessageBox.information(self, "Undo", message)
            return None
        self.undo_button.setText("Undo last step")
        self.steps.append('<br><span style="color:#4ADE80">Undone: ' + message
                          + "</span>")
        return record

    def retry_failed(self):
        index = int(self.retry_button.property("step_index") or -1)
        if index < 0 or self.runner_factory is None:
            return
        runner = self.runner_factory()
        runner.retry_step(self.plan_id, index)
        self.refresh()

    def show_history(self):
        if self.runner_factory is None or not self.plan_id:
            return
        rows = self.runner_factory().history(self.plan_id)
        text = "\n".join(
            "%d. %s — %s%s" % (row["step"], row["tool"], row["status"],
                              (" · " + row["result"]) if row["result"] else
                              (" · " + row["error"] if row["error"] else ""))
            for row in rows)
        QMessageBox.information(self, "What NOVA did", text or "Nothing has run yet.")
