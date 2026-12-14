"""Install NOVA's own brain off the UI thread.

Two downloads and a checksum each, so the window keeps drawing while a gigabyte
arrives. Progress is reported in bytes so the label can say something true.
"""
from PySide6.QtCore import QThread, Signal


class BrainInstallWorker(QThread):
    progress = Signal(int, int)          # done, total (0 when unknown)
    completed = Signal(str)              # the model label
    failed = Signal(str)

    def __init__(self, model_key="fast", base=None, parent=None):
        super().__init__(parent)
        self.model_key = str(model_key or "fast")
        self.base = base

    def run(self):
        from app.intelligence import local_brain

        try:
            self.progress.emit(0, 0)
            local_brain.install_server(self.base, self.progress.emit)
            model = local_brain.install_model(
                self.model_key, self.base, self.progress.emit)
            self.completed.emit(model.label)
        except Exception as error:                             # noqa: BLE001
            self.failed.emit(f"{type(error).__name__}: {error}")
