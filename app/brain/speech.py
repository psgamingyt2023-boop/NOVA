"""Queued offline speech output for NOVA.

Adapted from the pyttsx3/SAPI5 speech pattern in itvikash/jarvis
(MIT License; see THIRD_PARTY_NOTICES.md). NOVA owns the queue, lifecycle,
voice selection and UI callbacks; no microphone or network access is performed.
"""
from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class SpeechConfig:
    rate: int = 175
    volume: float = 1.0
    voice_id: str | None = None


class SpeechOutput:
    """Serialize TTS on one worker so concurrent replies never overlap."""

    _STOP = object()

    def __init__(
        self,
        config: SpeechConfig | None = None,
        *,
        engine_factory: Callable[[], object] | None = None,
        on_state: Callable[[str], None] | None = None,
    ):
        self.config = config or SpeechConfig()
        self._engine_factory = engine_factory or self._default_engine_factory
        self._on_state = on_state or (lambda state: None)
        self._queue: queue.Queue = queue.Queue(maxsize=32)
        self._thread: threading.Thread | None = None
        self._closed = False
        self._lock = threading.Lock()
        self._engine = None

    @staticmethod
    def _default_engine_factory():
        import pyttsx3
        return pyttsx3.init(driverName="sapi5")

    def speak(self, text: str) -> bool:
        """Queue a bounded spoken response; return False if busy/closed."""
        value = str(text or "").strip()
        if not value or len(value) > 8_000:
            return False
        with self._lock:
            if self._closed:
                return False
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run, name="NOVA-TTS", daemon=True
                )
                self._thread.start()
            try:
                self._queue.put_nowait(value)
                return True
            except queue.Full:
                return False

    def stop(self) -> None:
        """Stop current playback and discard queued replies."""
        engine = self._engine
        if engine is not None:
            try:
                engine.stop()
            except Exception:
                pass
        while True:
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except queue.Empty:
                break

    def close(self, timeout: float = 2.0) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            thread = self._thread
            if thread is not None:
                try:
                    self._queue.put_nowait(self._STOP)
                except queue.Full:
                    self.stop()
                    try:
                        self._queue.put_nowait(self._STOP)
                    except queue.Full:
                        pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(max(0.0, min(10.0, float(timeout))))

    def _run(self) -> None:
        try:
            engine = self._engine_factory()
            self._engine = engine
            engine.setProperty("rate", max(100, min(260, int(self.config.rate))))
            engine.setProperty("volume", max(0.0, min(1.0, float(self.config.volume))))
            if self.config.voice_id:
                engine.setProperty("voice", self.config.voice_id)
            while True:
                item = self._queue.get()
                try:
                    if item is self._STOP:
                        return
                    self._on_state("speaking")
                    engine.say(item)
                    engine.runAndWait()
                    self._on_state("idle")
                finally:
                    self._queue.task_done()
        except Exception:
            self._on_state("error")
        finally:
            self._engine = None
            self._on_state("idle")
