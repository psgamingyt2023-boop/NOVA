from threading import Event

from PySide6.QtCore import QThread, Signal

from .indexer import index_folder


class FileIndexWorker(QThread):
    progress = Signal(str, int, int)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, root, database_path, parent=None):
        super().__init__(parent)
        self.root = root
        self.database_path = database_path
        self.stop_event = Event()

    def cancel(self):
        self.stop_event.set()

    def run(self):
        try:
            result = index_folder(
                self.root,
                self.database_path,
                stop_event=self.stop_event,
                progress=lambda record, indexed, skipped:
                    self.progress.emit(record.name, indexed, skipped),
            )
            self.completed.emit(result)
        except Exception as error:
            self.failed.emit(str(error))
