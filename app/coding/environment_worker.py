"""Background worker for isolated project dependency installation."""
from threading import Event

from PySide6.QtCore import QThread, Signal

from app.coding.environment import install_project_dependencies


class ProjectDependencyWorker(QThread):
    progress = Signal(str)
    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, project_path, parent=None):
        super().__init__(parent)
        self.project_path = str(project_path)
        self._cancelled = Event()

    def cancel(self):
        self._cancelled.set()

    def run(self):
        try:
            result = install_project_dependencies(
                self.project_path, self._cancelled, self.progress.emit
            )
            self.completed.emit(result)
        except Exception as error:
            self.failed.emit(str(error))
