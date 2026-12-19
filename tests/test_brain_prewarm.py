"""The first question must not pay the model's load time.

"it sometimes either replies very very late or dont reply" - part of that is the offline
model starting on the first question instead of while the window opens.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NOVA_SKIP_DEFERRED_STARTUP", "1")


def _window():
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication

    from app.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    QStandardPaths.setTestModeEnabled(True)
    window = MainWindow()
    window.speak = lambda text: None
    window._task_speak = lambda text: None
    window._save_chat = lambda: None
    return app, window


def test_an_installed_model_is_warmed_without_blocking_the_window(monkeypatch):
    from app.intelligence import local_brain

    calls = []

    class _Brain:
        available = True

        def start(self, timeout=60):
            calls.append(timeout)
            return True

    monkeypatch.setattr(local_brain, "shared_brain", lambda base=None: _Brain())
    app, window = _window()
    try:
        assert window._preload_local_brain_work() is True
        assert calls and calls[0] >= 60
    finally:
        window.close()
        app.processEvents()


def test_nothing_is_started_when_no_model_is_installed(monkeypatch):
    from app.intelligence import local_brain

    class _Brain:
        available = False

        def start(self, timeout=60):
            raise AssertionError("nothing should start without a model on disk")

    monkeypatch.setattr(local_brain, "shared_brain", lambda base=None: _Brain())
    app, window = _window()
    try:
        assert window._preload_local_brain_work() is False
    finally:
        window.close()
        app.processEvents()


def test_a_failing_warm_up_does_not_break_the_window(monkeypatch):
    from app.intelligence import local_brain

    class _Brain:
        available = True

        def start(self, timeout=60):
            raise RuntimeError("the server would not start")

    monkeypatch.setattr(local_brain, "shared_brain", lambda base=None: _Brain())
    app, window = _window()
    try:
        assert window._preload_local_brain_work() is False
    finally:
        window.close()
        app.processEvents()
