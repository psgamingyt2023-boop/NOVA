"""The first-run panel: every dependency, green or one line to fix it.

Shown once after onboarding, and any time from Settings. The ping runs in a
worker so the panel cannot freeze the window while a provider is slow.
"""
import logging

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)

from app.core.health import Check, run_checks

log = logging.getLogger("NOVA.health.ui")


class HealthWorker(QThread):
    done = Signal(list)

    def __init__(self, options, parent=None):
        super().__init__(parent)
        self.options = dict(options or {})

    def run(self):
        try:
            checks = run_checks(**self.options)
        except Exception as error:                             # noqa: BLE001
            log.exception("Health check failed")
            checks = [Check("Check", False, "The check itself failed: " + str(error), "")]
        self.done.emit(checks)


class HealthDialog(QDialog):
    def __init__(self, options, parent=None):
        super().__init__(parent)
        self.setWindowTitle("NOVA check")
        self.setMinimumWidth(560)
        self.options = dict(options or {})
        self.worker = None
        layout = QVBoxLayout(self)
        intro = QLabel("Six things NOVA needs. Anything marked FIX has the one line to fix it.")
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        layout.addWidget(intro)
        self.rows = QVBoxLayout()
        layout.addLayout(self.rows)
        self.status = QLabel("Checking…")
        self.status.setObjectName("muted")
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.recheck = QPushButton("Check again")
        self.recheck.clicked.connect(self.run_checks)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        buttons.addWidget(self.recheck)
        buttons.addStretch()
        buttons.addWidget(close)
        layout.addLayout(buttons)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.worker:
            self.run_checks()

    def _clear_rows(self):
        while self.rows.count():
            item = self.rows.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def run_checks(self):
        self._clear_rows()
        self.status.setText("Checking…")
        self.recheck.setEnabled(False)
        self.worker = HealthWorker(self.options, self)
        self.worker.done.connect(self.show_results)
        self.worker.finished.connect(lambda: self.recheck.setEnabled(True))
        self.worker.start()

    def show_results(self, checks):
        self._clear_rows()
        for check in checks:
            label = QLabel(check.line)
            label.setWordWrap(True)
            label.setStyleSheet("color: #7CE38B;" if check.ok else "color: #FFB86B;")
            self.rows.addWidget(label)
        broken = [check for check in checks if not check.ok]
        self.status.setText(
            "All good." if not broken
            else "%d thing(s) to fix before voice works properly." % len(broken)
        )
