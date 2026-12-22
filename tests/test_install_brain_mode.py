"""One setup, everything in it: the model arrives while the setup is still running.

The model cannot ride inside the release asset (2 GiB cap), so the setup runs
NOVA in a download mode and waits. These tests hold the three outcomes that mode
has to report honestly: done, stopped, failed.
"""

import os
import pathlib

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from app.intelligence import local_brain


def _window(monkeypatch, behaviour):
    from PySide6.QtWidgets import QApplication

    from app.ui.brain_install_window import BrainInstallWindow

    app = QApplication.instance() or QApplication([])
    window = BrainInstallWindow("smart")

    def fake_install(key, base=None, progress=None, should_stop=None):
        if progress:
            progress(100, 400)
        if behaviour == "stop":
            raise local_brain.DownloadStopped("stopped")
        if behaviour == "fail":
            raise OSError("no route to host")
        return local_brain.MODELS[key]

    monkeypatch.setattr(local_brain, "install_model", fake_install)
    return app, window


def test_a_finished_install_reports_success(monkeypatch):
    app, window = _window(monkeypatch, "ok")
    try:
        window._work()
        app.processEvents()
        assert window.result == 0
        assert "installed" in window.status.text().lower()
    finally:
        window.close()


def test_a_stopped_install_keeps_what_it_has_and_says_so(monkeypatch):
    app, window = _window(monkeypatch, "stop")
    try:
        window._work()
        app.processEvents()
        assert window.result == 2
        assert "stopped" in window.status.text().lower()
    finally:
        window.close()


def test_a_failed_install_is_not_a_dead_end(monkeypatch):
    app, window = _window(monkeypatch, "fail")
    try:
        window._work()
        app.processEvents()
        assert window.result == 1
        text = window.status.text().lower()
        assert "did not arrive" in text
        assert "key still works" in text, "he needs a way forward with no model"
    finally:
        window.close()


def test_progress_says_a_real_percentage_and_size(monkeypatch):
    app, window = _window(monkeypatch, "ok")
    try:
        window._paint_progress(1_000_000_000, 2_104_932_768)
        assert window.progress.value() == 1_000_000_000
        assert "%" in window.progress.text() and "GB" in window.progress.text()
    finally:
        window.close()


def test_the_setup_no_longer_downloads_a_model():
    """He said he does not need local models: the cloud answers in about a second.

    So the setup installs the app and nothing else, and the installer is small again.
    The download window still exists for anyone who installs a model on purpose.
    """
    script = pathlib.Path(__file__).resolve().parents[1] / "installer" / "NOVA.iss"
    text = script.read_text(encoding="utf-8", errors="replace")
    assert "--install-brain" not in text
    assert "CurStepChanged" not in text


def test_the_build_does_not_stage_a_model_or_a_runtime():
    workflow = (pathlib.Path(__file__).resolve().parents[1]
                / ".github" / "workflows" / "windows-build.yml").read_text(encoding="utf-8")
    # The release notes still mention the history, which is fine; what must not come
    # back is anything that fetches a model or a runtime into the build.
    assert "llama-b13265" not in workflow
    assert ".gguf" not in workflow.lower()
    assert "installer/brain" not in workflow and "installer\\brain" not in workflow
