"""Background worker for building an app from a description.

Same shape as the coding harness worker: every stage the builder reaches is
forwarded to the UI thread, and stop() reaches the builder immediately, so a
stop kills the process that is running instead of waiting for the build to end.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.coding.app_builder import AppBuilder


class AppBuilderWorker(QThread):
    event = Signal(object)        # one builder event dict
    completed = Signal(object)    # BuildResult
    failed = Signal(str)

    def __init__(self, workspace, description, parent=None):
        super().__init__(parent)
        self.workspace = str(workspace)
        self.description = str(description)
        self.builder = None
        self._cancelled = False

    def cancel(self):
        """Stop now: the running app process is killed, the loop checks the flag."""
        self._cancelled = True
        if self.builder is not None:
            self.builder.stop()

    def run(self):
        try:
            self.builder = AppBuilder(Path(self.workspace), on_event=self.event.emit)
            if self._cancelled:
                self.builder.stop()
            result = self.builder.build(self.description)
            if self._cancelled and result.status != "blocked":
                result.status = "blocked"
                result.error = "Stopped by the user."
            self.completed.emit(result)
        except Exception as error:                             # noqa: BLE001
            self.failed.emit(str(error))
