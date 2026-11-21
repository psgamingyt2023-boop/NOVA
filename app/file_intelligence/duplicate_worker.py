from threading import Event

from PySide6.QtCore import QThread, Signal

from .duplicates import find_duplicates
from .scanner import iter_files


class DuplicateWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, root, parent=None):
        super().__init__(parent)
        self.root = root
        self.stop_event = Event()

    def cancel(self):
        self.stop_event.set()

    def run(self):
        try:
            result = find_duplicates(
                iter_files(self.root, stop_event=self.stop_event),
                stop_event=self.stop_event,
            )
            self.completed.emit(result)
        except Exception as error:
            self.failed.emit(str(error))
