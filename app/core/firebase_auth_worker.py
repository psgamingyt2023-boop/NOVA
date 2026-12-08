from PySide6.QtCore import QThread, Signal
from threading import Event

from app.core.firebase_auth import google_sign_in, refresh_firebase_session


class FirebaseAuthWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, firebase_api_key, desktop_client_id="", refresh_only=False, parent=None):
        super().__init__(parent)
        self.firebase_api_key = firebase_api_key
        self.desktop_client_id = desktop_client_id
        self.refresh_only = refresh_only
        self._cancelled = Event()

    def cancel(self):
        self._cancelled.set()

    def run(self):
        try:
            user = (
                refresh_firebase_session(self.firebase_api_key)
                if self.refresh_only
                else google_sign_in(self.firebase_api_key, self.desktop_client_id, cancel_event=self._cancelled)
            )
            self.completed.emit(user)
        except Exception as error:
            self.failed.emit(str(error))
