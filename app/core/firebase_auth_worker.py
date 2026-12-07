from PySide6.QtCore import QThread, Signal
from threading import Event

from app.core.firebase_auth import google_sign_in


class FirebaseAuthWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, firebase_api_key, desktop_client_id, parent=None):
        super().__init__(parent)
        self.firebase_api_key = firebase_api_key
        self.desktop_client_id = desktop_client_id
        self._cancelled = Event()

    def cancel(self):
        self._cancelled.set()

    def run(self):
        try:
            user = google_sign_in(self.firebase_api_key, self.desktop_client_id, cancel_event=self._cancelled)
            self.completed.emit(user)
        except Exception as error:
            self.failed.emit(str(error))
