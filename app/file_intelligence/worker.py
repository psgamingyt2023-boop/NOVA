from threading import Event
from time import monotonic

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
            last_update = [0.0]

            def report_progress(record, indexed, skipped):
                now = monotonic()
                if indexed == 1 or now - last_update[0] >= 0.25:
                    self.progress.emit(record.name, indexed, skipped)
                    last_update[0] = now

            result = index_folder(
                self.root,
                self.database_path,
                stop_event=self.stop_event,
                progress=report_progress,
            )
            self.completed.emit(result)
        except Exception as error:
            self.failed.emit(str(error))
