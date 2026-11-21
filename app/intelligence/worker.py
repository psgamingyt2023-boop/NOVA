from PySide6.QtCore import QThread, Signal

from .providers import ask_ai


class AIRequestWorker(QThread):
    completed = Signal(str, str)
    failed = Signal(str)

    def __init__(self, prompt, history=None, parent=None):
        super().__init__(parent)
        self.prompt = prompt
        self.history = list(history or [])

    def run(self):
        try:
            provider, answer = ask_ai(self.prompt, self.history)
            self.completed.emit(provider, answer)
        except Exception as error:
            self.failed.emit(str(error))
