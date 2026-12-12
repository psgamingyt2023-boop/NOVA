"""Bridge between the Qt voice listener and a worker that is waiting for an answer.

The approval question is asked on a worker thread, but the words come from the
Qt signal on the UI thread. This object holds the handoff: offer() is called by
the UI, listen() blocks the worker until a line arrives or the timeout expires.
"""
from __future__ import annotations

import queue
from typing import Optional

from PySide6.QtCore import QObject, Slot


class VoiceAnswerBridge(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._answers: "queue.Queue[str]" = queue.Queue(maxsize=8)
        self._armed = False

    def arm(self) -> None:
        """Start listening for one answer; drops anything said before the question."""
        self._armed = True
        while True:
            try:
                self._answers.get_nowait()
            except queue.Empty:
                break

    def disarm(self) -> None:
        self._armed = False

    @Slot(str)
    def offer(self, text: str) -> None:
        if not self._armed:
            return
        try:
            self._answers.put_nowait(str(text))
        except queue.Full:
            pass

    def listen(self, timeout: float = 8.0) -> Optional[str]:
        try:
            return self._answers.get(timeout=max(0.1, float(timeout)))
        except queue.Empty:
            return None
