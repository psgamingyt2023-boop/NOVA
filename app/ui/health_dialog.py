"""The first-run panel: every dependency, green or one line to fix it.

Two rules shape this panel. A failing row is repaired by the app itself wherever
the app can, and the row turns green on its own without anyone clicking. What
cannot be repaired becomes one file he can send, so the next round is a fix
instead of a guess.
"""
import logging
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)

from app.core.diagnostics_report import DiagnosticsInput, default_report_path, write_report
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


class HealWorker(QThread):
    """Repair what can be repaired, then look again."""

    done = Signal(list, list)          # checks after the repairs, repairs attempted

    def __init__(self, healer, options, broken, parent=None):
        super().__init__(parent)
        self.healer = healer
        self.options = dict(options or {})
        self.broken = list(broken)

    def run(self):
        repairs = []
        try:
            for check in self.broken:
                name = getattr(check, "name", "")
                if self.healer is not None and self.healer.can_repair(name):
                    repairs.append(self.healer.heal(name))
            checks = run_checks(**self.options)
        except Exception as error:                             # noqa: BLE001
            log.exception("Self-repair failed")
            checks = [Check("Check", False, "The repair itself failed: " + str(error), "")]
        self.done.emit(checks, repairs)


class HealthDialog(QDialog):
    def __init__(self, options, parent=None):
        super().__init__(parent)
        self.setWindowTitle("NOVA check")
        self.setMinimumWidth(620)
        self.options = dict(options or {})
        self.healer = self.options.pop("healer", None)
        self.version = str(self.options.pop("version", "") or "")
        self.data_dir = str(self.options.pop("data_dir", "") or "")
        self.last_checks = []
        self.last_repairs = []
        self.last_errors = []
        self.worker = None
        self.heal_worker = None
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Six things NOVA needs. NOVA repairs what it can by itself and the row turns "
            "green. Anything it cannot repair gets one report you can send.")
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        layout.addWidget(intro)
        self.rows = QVBoxLayout()
        layout.addLayout(self.rows)
        self.repair_note = QLabel("")
        self.repair_note.setObjectName("muted")
        self.repair_note.setWordWrap(True)
        layout.addWidget(self.repair_note)
        self.status = QLabel("Checking…")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.recheck = QPushButton("Check again")
        self.recheck.clicked.connect(self.run_checks)
        self.save_report = QPushButton("Save diagnostic report")
        self.save_report.setEnabled(False)
        self.save_report.clicked.connect(self.save_diagnostic_report)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        buttons.addWidget(self.recheck)
        buttons.addWidget(self.save_report)
        buttons.addStretch()
        buttons.addWidget(close)
        layout.addLayout(buttons)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.worker and not self.heal_worker:
            self.run_checks()

    def _clear_rows(self):
        while self.rows.count():
            item = self.rows.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def run_checks(self):
        self._clear_rows()
        self.repair_note.setText("")
        self.status.setText("Checking…")
        self.recheck.setEnabled(False)
        self.save_report.setEnabled(False)
        self.worker = HealthWorker(self.options, self)
        self.worker.done.connect(self.show_results)
        self.worker.finished.connect(lambda: self.recheck.setEnabled(True))
        self.worker.start()

    def show_results(self, checks):
        self._clear_rows()
        self.last_checks = list(checks)
        for check in checks:
            label = QLabel(check.line)
            label.setWordWrap(True)
            label.setStyleSheet("color: #7CE38B;" if check.ok else "color: #FFB86B;")
            self.rows.addWidget(label)
        broken = [check for check in checks if not check.ok]
        repairable = [check for check in broken
                      if self.healer is not None and self.healer.can_repair(check.name)]
        if repairable:
            self.status.setText("Repairing %d thing(s) now…" % len(repairable))
            self.heal_worker = HealWorker(self.healer, self.options, repairable, self)
            self.heal_worker.done.connect(self.show_healed)
            self.heal_worker.start()
            return
        self.status.setText(
            "All good." if not broken
            else "%d thing(s) still need you. Save the report and send it." % len(broken))
        self.save_report.setEnabled(bool(broken))

    def show_healed(self, checks, repairs):
        self.last_repairs = list(repairs)
        self._clear_rows()
        self.last_checks = list(checks)
        for check in checks:
            label = QLabel(check.line)
            label.setWordWrap(True)
            label.setStyleSheet("color: #7CE38B;" if check.ok else "color: #FFB86B;")
            self.rows.addWidget(label)
        fixed = [repair for repair in repairs if getattr(repair, "fixed", False)]
        failed = [repair for repair in repairs if not getattr(repair, "fixed", False)]
        lines = []
        for repair in fixed:
            lines.append("Repaired by NOVA · " + repair.line)
        for repair in failed:
            lines.append("Could not repair · " + repair.line)
        self.repair_note.setText("\n".join(lines))
        broken = [check for check in checks if not check.ok]
        if broken:
            self.status.setText(
                "%d repaired, %d still need you. Save the report and send it." % (
                    len(fixed), len(broken)))
        else:
            self.status.setText(
                "All good.%s" % (" %d repaired by NOVA." % len(fixed) if fixed else ""))
        self.save_report.setEnabled(bool(broken) or bool(failed))
        self.heal_worker = None

    def save_diagnostic_report(self):
        folder = Path(self.data_dir) if self.data_dir else Path.home() / "NOVA"
        target = default_report_path(folder, self.version)
        try:
            path = write_report(target, DiagnosticsInput(
                version=self.version,
                checks=self.last_checks,
                repairs=self.last_repairs,
                errors=self.last_errors,
                reproduction="",
                extra={"installer": self.version},
            ))
        except Exception as error:                             # noqa: BLE001
            self.status.setText("Could not write the report: " + str(error))
            return
        self.status.setText("Report saved: " + str(path))
        self.save_report.setEnabled(False)
