"""One screen that gets every Windows permission out of the way before it matters.

Each row names the capability, what it is for, what breaks without it, and its
real status. The button opens the exact Windows page, because an app cannot grant
itself these. When he comes back to the window, the statuses are probed again and
the rows turn green without a restart.

"Do them in order" walks the list: it opens the page for the first capability that
is off, waits for him to come back, re-checks, and moves to the next one, ending
with a plain summary of what is on, what is still off, and what will not work.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from app.core import permissions as perms

GREEN = "#4ADE80"
RED = "#F87171"
GREY = "#8CB9E8"


class PermissionsDialog(QDialog):
    """The list, the deep links, and the honest summary."""

    walked = Signal(str)          # the summary text after a walk

    def __init__(self, parent=None, probes=None):
        super().__init__(parent)
        self.setWindowTitle("NOVA permissions")
        self.resize(720, 640)
        self.probes = probes
        self.states = []
        self.rows = {}
        self.walking = False
        self._walk_index = 0

        outer = QVBoxLayout(self)
        intro = QLabel(
            "Windows decides these, not NOVA. Each row opens the page where the switch "
            "lives; come back here and NOVA re-checks it by itself.")
        intro.setWordWrap(True)
        outer.addWidget(intro)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        self.rows_layout = QVBoxLayout(body)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        outer.addWidget(self.summary_label)

        buttons = QHBoxLayout()
        self.walk_button = QPushButton("Do them in order")
        self.walk_button.clicked.connect(self.walk)
        buttons.addWidget(self.walk_button)
        self.recheck_button = QPushButton("Check again")
        self.recheck_button.clicked.connect(self.refresh)
        buttons.addWidget(self.recheck_button)
        buttons.addStretch()
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.accept)
        buttons.addWidget(close_button)
        outer.addLayout(buttons)

        self.refresh()

    # -- status ------------------------------------------------------------
    def refresh(self):
        self.states = perms.check_all(self.probes)
        for state in self.states:
            row = self.rows.get(state.capability.key)
            if row is None:
                row = self._build_row(state.capability)
                self.rows[state.capability.key] = row
            status = row["status"]
            status.setText(perms.STATUS_WORDS.get(state.status, state.status))
            status.setStyleSheet(
                "color: %s; font-weight: 600;" % (GREEN if state.ok else
                                                  RED if state.status == perms.OFF else GREY))
            row["detail"].setText(state.detail)
        self.summary_label.setText(perms.summary(self.states))
        return self.states

    def _build_row(self, capability):
        wrapper = QWidget()
        layout = QVBoxLayout(wrapper)
        layout.setContentsMargins(0, 6, 0, 6)
        top = QHBoxLayout()
        title = QLabel(capability.title)
        title.setStyleSheet("color: #DCEAFF; font-weight: 600;")
        top.addWidget(title, 1)
        status = QLabel("")
        top.addWidget(status)
        button = QPushButton("Open Windows settings")
        button.setEnabled(bool(capability.link))
        button.clicked.connect(lambda _=False, link=capability.link: self.open_page(link))
        top.addWidget(button)
        layout.addLayout(top)
        why = QLabel(capability.why)
        why.setWordWrap(True)
        layout.addWidget(why)
        breaks = QLabel("Without it: " + capability.breaks)
        breaks.setWordWrap(True)
        breaks.setStyleSheet("color: #FCA5A5;")
        layout.addWidget(breaks)
        if capability.fix_in_app and not capability.link:
            fix = QLabel(capability.fix_in_app)
            fix.setWordWrap(True)
            fix.setStyleSheet("color: %s;" % GREY)
            layout.addWidget(fix)
        detail = QLabel("")
        detail.setStyleSheet("color: %s;" % GREY)
        detail.setWordWrap(True)
        layout.addWidget(detail)
        self.rows_layout.addWidget(wrapper)
        return {"status": status, "detail": detail, "button": button}

    def open_page(self, link):
        if link:
            QDesktopServices.openUrl(QUrl(link))

    # -- the guided walk ---------------------------------------------------
    def walk(self):
        self.walking = True
        self._walk_index = 0
        self._walk_next()

    def _walk_next(self):
        states = self.refresh()
        missing = [state for state in states if state.status == perms.OFF]
        if not missing:
            self.walking = False
            self.walk_button.setText("Do them in order")
            text = perms.summary(states)
            self.summary_label.setText(text)
            self.walked.emit(text)
            return
        state = missing[0]
        self.walk_button.setText("Waiting for %s..." % state.capability.title)
        self.open_page(state.capability.link)
        # Re-check when he comes back to this window; no restart, no button.
        QTimer.singleShot(1500, self._recheck_if_active)

    def _recheck_if_active(self):
        if not self.walking:
            return
        if not self.isActiveWindow():
            QTimer.singleShot(1500, self._recheck_if_active)
            return
        states = self.refresh()
        if perms.first_missing(states) is None:
            self._walk_next()

    def changeEvent(self, event):
        # Returning from a Windows settings page re-checks everything.
        if event.type() == event.Type.ActivationChange and self.isActiveWindow():
            self.refresh()
        super().changeEvent(event)

    def summary_text(self) -> str:
        return self.summary_label.text()
