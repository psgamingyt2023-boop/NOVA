"""Scan workers: the scan runs off the UI thread and can be stopped at any moment."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.platform.defender import DefenderScan
from app.platform.pc_selftest import PcSelfTest
from app.platform.persistence_scan import PcScan


class DefenderScanWorker(QThread):
    event = Signal(object)
    finished_with = Signal(str, str)      # stage, message

    def __init__(self, kind="quick", parent=None):
        super().__init__(parent)
        self.kind = str(kind)
        self.scan = None

    def cancel(self):
        if self.scan is not None:
            self.scan.stop()

    def run(self):
        self.scan = DefenderScan(on_event=self.event.emit)
        started = self.scan.start(self.kind)
        if not started:
            self.finished_with.emit("error", self.scan.error)
            return
        while self.scan.running():
            self.msleep(200)
            if self.isInterruptionRequested():
                self.scan.stop()
        self.finished_with.emit(self.scan.stage, self.scan.error or "Scan finished")


class PcScanWorker(QThread):
    event = Signal(object)
    completed = Signal(object)            # ScanReport

    def __init__(self, audit_path=None, parent=None):
        super().__init__(parent)
        self.audit_path = Path(audit_path) if audit_path else None
        self.scan = None

    def cancel(self):
        if self.scan is not None:
            self.scan.stop()

    def run(self):
        self.scan = PcScan(on_event=self.event.emit)
        try:
            report = self.scan.run(audit_path=self.audit_path)
        except Exception as error:                        # noqa: BLE001
            self.event.emit({"stage": "error", "detail": str(error)[:400]})
            return
        self.completed.emit(report)


class SelfTestWorker(QThread):
    """Run the Windows control self-test off the UI thread."""

    done = Signal(object)                 # SelfTestReport

    def __init__(self, screenshot_dir=None, parent=None):
        super().__init__(parent)
        self.screenshot_dir = Path(screenshot_dir) if screenshot_dir else None

    def run(self):
        try:
            report = PcSelfTest(screenshot_dir=self.screenshot_dir).run()
        except Exception as error:                        # noqa: BLE001
            self.done.emit(error)
            return
        self.done.emit(report)
