"""The Jobs view: what runs on its own, when it next runs, and the switch.

A job is a sentence he said once ("every Monday summarise my week") with a schedule
attached. This panel shows every job with its next run, a switch that is the only
thing standing between it and running, and a button to run it now so he can see what
it does before trusting it to a schedule.
"""
from __future__ import annotations

import time
from datetime import datetime

from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from app.core import jobs as jobs_module


class JobsPanel(QWidget):
    """Jobs listed with their schedule; add one by saying when and what."""

    def __init__(self, store=None, on_run_now=None, on_stop=None, parent=None):
        super().__init__(parent)
        self.store = store
        self.on_run_now = on_run_now
        self.on_stop = on_stop
        self._job_ids = []
        layout = QVBoxLayout(self)
        heading = QLabel("JOBS")
        heading.setObjectName("heading")
        layout.addWidget(heading)

        # What is running right now, so he can leave something working and come back
        # to find it here instead of hunting through the chat.
        self.live_label = QLabel("Nothing running right now.")
        self.live_label.setObjectName("muted")
        self.live_label.setWordWrap(True)
        layout.addWidget(self.live_label)
        self.stop_live_button = QPushButton("Stop it")
        self.stop_live_button.clicked.connect(self.stop_live)
        self.stop_live_button.hide()
        live_row = QHBoxLayout()
        live_row.addWidget(self.stop_live_button)
        live_row.addStretch()
        layout.addLayout(live_row)
        hint = QLabel("Say when and what, once. \"Every Monday at 9 summarise my week.\" "
                      "A switched-off job never runs.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        row = QHBoxLayout()
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("every day at 8 check my calendar for today")
        self.entry.returnPressed.connect(self.add_job)
        row.addWidget(self.entry, 1)
        self.add_button = QPushButton("Add job")
        self.add_button.clicked.connect(self.add_job)
        row.addWidget(self.add_button)
        layout.addLayout(row)

        self.list = QListWidget()
        layout.addWidget(self.list, 1)

        controls = QHBoxLayout()
        self.toggle_button = QPushButton("Switch off")
        self.toggle_button.clicked.connect(self.toggle_selected)
        controls.addWidget(self.toggle_button)
        self.run_button = QPushButton("Run it now")
        self.run_button.clicked.connect(self.run_selected)
        controls.addWidget(self.run_button)
        self.delete_button = QPushButton("Delete job")
        self.delete_button.clicked.connect(self.delete_selected)
        controls.addWidget(self.delete_button)
        controls.addStretch()
        layout.addLayout(controls)

        self.note = QLabel("")
        self.note.setObjectName("muted")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.refresh()

    # -- live runs ---------------------------------------------------------
    def set_live_runs(self, rows):
        """Show the runs that are live: what each one is doing, and a way to stop it."""
        rows = list(rows or [])
        try:
            if not rows:
                self.live_label.setText("Nothing running right now.")
                self.stop_live_button.hide()
                return rows
            lines = [row["sentence"] + "  (" + row["goal"][:80] + ")" for row in rows]
            self.live_label.setText("RUNNING NOW\n" + "\n".join(lines))
            self.stop_live_button.show()
        except RuntimeError:
            return rows
        return rows

    def stop_live(self):
        if self.on_stop is not None:
            self.on_stop()
        return True

    # -- data --------------------------------------------------------------
    def refresh(self):
        self.list.clear()
        self._job_ids = []
        if self.store is None:
            return
        now = time.time()
        for job in self.store.all():
            state = "on" if job.enabled else "off"
            when = datetime.fromtimestamp(job.next_run(now)).strftime("%a %d %b, %H:%M")
            tail = job.last_error or job.last_result
            line = "%s · %s · %s · next %s" % (job.title, job.describe(), state, when)
            if tail:
                line += "\n    last run: " + tail.replace("\n", " ")[:160]
            item = QListWidgetItem(line)
            item.setToolTip(job.goal)
            self.list.addItem(item)
            self._job_ids.append(job.job_id)

    def selected_job(self):
        row = self.list.currentRow()
        if row < 0 or row >= len(self._job_ids) or self.store is None:
            return None
        return self.store.get(self._job_ids[row])

    # -- actions -----------------------------------------------------------
    def add_job(self):
        text = self.entry.text().strip()
        if not text or self.store is None:
            return None
        job = jobs_module.parse_job(text)
        if job is None:
            self.note.setText("That has no schedule in it. Try \"every Monday at 9 "
                              "summarise my week\" or \"every 2 hours check my inbox\".")
            return None
        self.store.save(job)
        self.entry.clear()
        self.note.setText("Added: " + job.title + ", " + job.describe() + ".")
        self.refresh()
        return job

    def toggle_selected(self):
        job = self.selected_job()
        if job is None:
            self.note.setText("Pick a job first.")
            return None
        updated = self.store.set_enabled(job.job_id, not job.enabled)
        self.note.setText(("Switched on: " if updated.enabled else "Switched off: ")
                          + updated.title)
        self.refresh()
        return updated

    def delete_selected(self):
        job = self.selected_job()
        if job is None:
            self.note.setText("Pick a job first.")
            return None
        self.store.delete(job.job_id)
        self.note.setText("Deleted: " + job.title + ". It will not run again.")
        self.refresh()
        return True

    def run_selected(self):
        job = self.selected_job()
        if job is None:
            self.note.setText("Pick a job first.")
            return None
        if self.on_run_now is not None:
            self.on_run_now(job)
        self.note.setText("Running now: " + job.title)
        return job
