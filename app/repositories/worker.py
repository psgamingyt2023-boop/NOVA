"""Background GitHub repository indexing worker."""
from PySide6.QtCore import QThread, Signal
from app.repositories.knowledge import RepositoryKnowledge


class RepositoryIndexWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)

    def __init__(self, url, database_path, parent=None):
        super().__init__(parent)
        self.url = str(url)
        self.database_path = database_path

    def run(self):
        try:
            index = RepositoryKnowledge(self.database_path)
            result = index.add_repository(
                self.url,
                progress=lambda current, total: self.progress.emit(current, total),
            )
            self.completed.emit(result)
        except Exception as error:
            self.failed.emit(f"{type(error).__name__}: {error}")
