from PySide6.QtCore import QThread, Signal
from threading import Event

from .providers import ask_ai


class AIRequestWorker(QThread):
    completed = Signal(str, str)
    failed = Signal(str)

    def __init__(self, prompt, history=None, parent=None):
        super().__init__(parent)
        self.prompt = prompt
        self.history = list(history or [])
        self._cancelled = Event()

    def cancel(self):
        """Suppress results from an in-flight request; urllib itself is not interruptible."""
        self._cancelled.set()

    def run(self):
        try:
            if self._cancelled.is_set():
                return
            provider, answer = ask_ai(self.prompt, self.history)
            if not self._cancelled.is_set():
                self.completed.emit(provider, answer)
        except Exception as error:
            if not self._cancelled.is_set():
                self.failed.emit(str(error))
