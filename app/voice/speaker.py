"""Optional local Windows speech output using pyttsx3/SAPI5."""
from PySide6.QtCore import QThread, Signal


class SpeechWorker(QThread):
    failed = Signal(str)

    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.text = str(text)[:2500]

    def run(self):
        try:
            import pyttsx3
            engine = pyttsx3.init()
            engine.setProperty("rate", 178)
            engine.say(self.text)
            engine.runAndWait()
            engine.stop()
        except Exception as error:
            self.failed.emit(str(error))
