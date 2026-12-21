"""Install NOVA's own brain off the UI thread.

Two downloads and a checksum each, so the window keeps drawing while a gigabyte
arrives. Progress is reported in bytes so the label can say something true.
"""
from PySide6.QtCore import QThread, Signal


class BrainInstallWorker(QThread):
    progress = Signal(int, int)          # done, total (0 when unknown)
    current = Signal(str)                # the model being fetched right now
    completed = Signal(str)              # what was installed
    failed = Signal(str)
    paused = Signal(str)                 # stopped on purpose, bytes kept

    def __init__(self, model_key="all", base=None, parent=None):
        super().__init__(parent)
        self.model_key = str(model_key or "all")
        self.base = base
        self._stop = False

    def stop(self):
        """Pause. The bytes already here stay, and the next run continues from them."""
        self._stop = True

    def _stopping(self):
        return self._stop

    def run(self):
        from app.intelligence import local_brain

        try:
            self.progress.emit(0, 0)
            local_brain.install_server(self.base, self.progress.emit)
            if self.model_key == "all":
                models = local_brain.install_all(
                    self.base, self.progress.emit, self.current.emit,
                    should_stop=self._stopping)
                self.completed.emit(", ".join(model.label for model in models))
                return
            model = local_brain.install_model(
                self.model_key, self.base, self.progress.emit,
                should_stop=self._stopping)
            self.completed.emit(model.label)
        except local_brain.DownloadStopped:
            self.paused.emit("Paused. It picks up where it left off.")
        except Exception as error:                             # noqa: BLE001
            self.failed.emit(f"{type(error).__name__}: {error}")


class BrainSpeedWorker(QThread):
    """Start the model once and time a short answer, so he sees the trade."""

    completed = Signal(str, float)       # model key, tokens per second
    failed = Signal(str)

    def __init__(self, model_key="fast", base=None, parent=None):
        super().__init__(parent)
        self.model_key = str(model_key or "fast")
        self.base = base

    def run(self):
        from app.intelligence import local_brain

        try:
            model = local_brain.MODELS.get(self.model_key)
            if model is None or not local_brain.is_installed(model, self.base):
                self.failed.emit("That model is not installed.")
                return
            brain = local_brain.LocalBrain(model=model, base=self.base)
            if not brain.start(timeout=180):
                self.failed.emit("The model did not start, so it could not be timed.")
                return
            try:
                rate = local_brain.measure_speed(brain)
            finally:
                brain.stop()
            if rate <= 0:
                self.failed.emit("The model answered nothing, so there was nothing to time.")
                return
            local_brain.save_speed(model.key, rate, self.base)
            self.completed.emit(model.key, rate)
        except Exception as error:                             # noqa: BLE001
            self.failed.emit(f"{type(error).__name__}: {error}")
