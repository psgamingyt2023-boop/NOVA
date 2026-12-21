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


def test_the_setup_actually_runs_the_download_mode():
    """If this line leaves the installer, the app installs with no brain in it."""
    script = pathlib.Path(__file__).resolve().parents[1] / "installer" / "NOVA.iss"
    text = script.read_text(encoding="utf-8", errors="replace")
    assert "--install-brain" in text
    assert "ewWaitUntilTerminated" in text, "the setup must wait for the model"
    assert "ResultCode <> 0" in text, "a failed download must be noticed, not ignored"
    assert "mbInformation" in text, "and it must be said out loud"
    main = pathlib.Path(__file__).resolve().parents[1] / "main.py"
    assert "--install-brain" in main.read_text(encoding="utf-8")


def test_the_build_does_not_pack_the_model_into_the_release_asset():
    """A 2 GB model in a release asset cannot publish; the runtime alone can."""
    workflow = (pathlib.Path(__file__).resolve().parents[1]
                / ".github" / "workflows" / "windows-build.yml").read_text(encoding="utf-8")
    assert "llama-b13265-bin-win-cpu-x64.zip" in workflow
    assert "qwen2.5-1.5b" not in workflow
    assert "qwen2.5-3b" not in workflow.lower()


def test_the_download_mode_exits_without_starting_the_app(monkeypatch):
    """The setup runs NOVA.exe --install-brain and waits for it to return.

    If that path fell through to the tray and the main window, the setup would hang
    with an assistant running behind it.
    """
    import sys

    import main as nova_main

    called = {}

    def fake_run_install(model_key="smart"):
        called["model"] = model_key
        return 0

    import app.ui.brain_install_window as window_module

    monkeypatch.setattr(window_module, "run_install", fake_run_install)
    monkeypatch.setattr(sys, "argv", ["NOVA.exe", "--install-brain"])
    # If anything below the install mode runs, this raises and the test fails loudly.
    monkeypatch.setattr("app.platform.single_instance.acquire",
                        lambda: (_ for _ in ()).throw(AssertionError("started the app")))
    assert nova_main.main() == 0
    assert called.get("model") == "smart"
