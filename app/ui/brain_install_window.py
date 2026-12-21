"""The window the setup shows while NOVA's brain is being downloaded.

The setup carries the runtime and the app, and fetches the model during the
install, because a 2 GB model cannot ride inside a release asset. This window is
what makes that honest: the person sees a real percentage, a real size, and a
button that stops it rather than a progress bar that lies.
"""
from __future__ import annotations

import threading

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QApplication, QLabel, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

from app.intelligence import local_brain


class BrainInstallWindow(QWidget):
    """One job: get the model onto disk, say how it is going, and report the result."""

    def __init__(self, model_key="smart", parent=None):
        super().__init__(parent)
        self.model_key = model_key
        self.result = 1
        self._stop = False
        self.setWindowTitle("NOVA is installing its brain")
        self.setMinimumWidth(460)
        self.setStyleSheet("background:#0B1220; color:#E6F2FF;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)

        heading = QLabel("Installing NOVA's brain")
        heading.setFont(QFont("Segoe UI", 15, QFont.Weight.DemiBold))
        layout.addWidget(heading)

        model = local_brain.MODELS.get(model_key)
        size = ("%.1f GB" % (model.bytes / (1024 ** 3))) if model else ""
        self.detail = QLabel(
            "One download, %s, checked against its own SHA-256. It stays on this PC and "
            "is used with no key, no account and no internet. You can leave this window "
            "alone; it closes itself." % size)
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet("color:#9FB6D0;")
        layout.addWidget(self.detail)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(True)
        self.progress.setStyleSheet(
            "QProgressBar{background:#132038; border:1px solid #23395C; border-radius:6px;"
            " height:20px; text-align:center; color:#E6F2FF;}"
            "QProgressBar::chunk{background:%s; border-radius:5px;}" % QColor(58, 156, 255).name())
        layout.addWidget(self.progress)

        self.status = QLabel("Starting...")
        self.status.setStyleSheet("color:#9FB6D0;")
        layout.addWidget(self.status)

        self.cancel_button = QPushButton("Stop the download")
        self.cancel_button.clicked.connect(self.stop)
        layout.addWidget(self.cancel_button, alignment=Qt.AlignmentFlag.AlignRight)

        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._start)

    # -- lifecycle ---------------------------------------------------------
    def begin(self):
        """Show, then start on the next tick so the window is painted first."""
        self.show()
        self.raise_()
        self.activateWindow()
        self._timer.start()

    def _start(self):
        self._timer.stop()
        threading.Thread(target=self._work, name="nova-brain-install", daemon=True).start()

    def stop(self):
        self._stop = True
        self.status.setText("Stopping. The part already here is kept for next time.")
        self.cancel_button.setEnabled(False)

    def _work(self):
        try:
            model = local_brain.install_model(
                self.model_key, None, self._on_progress, should_stop=lambda: self._stop)
            self.result = 0
            self._finish("%s is installed. NOVA can answer with no key." % model.label)
        except local_brain.DownloadStopped:
            self.result = 2
            self._finish("Stopped. NOVA will finish this the next time it starts.")
        except Exception as error:                             # noqa: BLE001
            self.result = 1
            self._finish("The brain did not arrive: %s. NOVA will try again when it "
                         "starts, and a free key still works meanwhile." % error)

    def _on_progress(self, done, total):
        # Called from the download thread; hop to the UI thread through the signal
        # queue rather than touching widgets directly.
        try:
            QTimer.singleShot(0, lambda: self._paint_progress(done, total))
        except RuntimeError:
            pass

    def _paint_progress(self, done, total):
        try:
            if total > 0:
                self.progress.setRange(0, total)
                self.progress.setValue(done)
                self.progress.setFormat("%d%% of %.1f GB" % (
                    int(100 * done / total), total / (1024 ** 3)))
                self.status.setText("Downloaded %.2f GB of %.2f GB" % (
                    done / (1024 ** 3), total / (1024 ** 3)))
            else:
                self.progress.setRange(0, 0)
                self.status.setText("Downloaded %.2f GB" % (done / (1024 ** 3)))
        except RuntimeError:
            pass

    def _finish(self, message):
        try:
            QTimer.singleShot(0, lambda: self._paint_finished(message))
        except RuntimeError:
            pass

    def _paint_finished(self, message):
        try:
            self.status.setText(message)
            self.detail.setText(message)
            self.progress.setRange(0, 1)
            self.progress.setValue(1)
            self.cancel_button.setText("Close")
            self.cancel_button.setEnabled(True)
            self.cancel_button.clicked.disconnect()
            self.cancel_button.clicked.connect(self.close)
            # Leave a successful install up long enough to be read, then get out of
            # the way of the setup's own "Finished" page.
            QTimer.singleShot(1800 if self.result == 0 else 6000, self.close)
        except RuntimeError:
            pass


def run_install(model_key="smart") -> int:
    """The whole --install-brain mode: a window, a download, and an exit code."""
    app = QApplication.instance() or QApplication([])
    window = BrainInstallWindow(model_key)
    window.begin()
    app.exec()
    return window.result
