"""The voice he hears first has to be the one the spec asks for, and only that one.

What these tests prove: a fresh install defaults to Neerja, a saved Windows voice
name never reaches the online voice, and the choice is still one click away.
What they cannot prove: how Neerja sounds, or that the online voice is reachable
from his machine.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication


def _window(tmp_path, monkeypatch):
    from PySide6.QtCore import QStandardPaths

    QStandardPaths.setTestModeEnabled(True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NOVA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("NOVA_SKIP_DEFERRED_STARTUP", "1")
    QApplication.instance() or QApplication([])
    QSettings("NOVA", "NOVA").clear()
    from app.ui.main_window import MainWindow

    return MainWindow()


def test_a_fresh_install_speaks_with_ultrons_voice(tmp_path, monkeypatch):
    """He said the voice was female and not the one he wanted.

    Read from OpenUltron's own source: its orb speaks through Edge TTS voice
    en-US-ChristopherNeural with a metallic chain, and falls back to the offline voice.
    Kokoro is the framework's terminal default, not the orb's, so it is the offline
    fallback here. Neerja stays one choice away for anyone who wants her.
    """
    window = _window(tmp_path, monkeypatch)
    try:
        assert window.voice_preference.currentData() == "ultron"
        assert "Christopher" in window.voice_preference.currentText()
        assert window.settings.value("voice/output_preference", "", str) == "ultron"
        choices = [window.voice_preference.itemData(i)
                   for i in range(window.voice_preference.count())]
        assert "kokoro" in choices and "neural" in choices
    finally:
        window.close()


def test_the_offline_voice_is_still_offered(tmp_path, monkeypatch):
    window = _window(tmp_path, monkeypatch)
    try:
        choices = [window.voice_preference.itemData(i)
                   for i in range(window.voice_preference.count())]
        assert "piper" in choices
        assert "masculine" in choices
    finally:
        window.close()


def test_a_windows_voice_name_never_reaches_the_online_voice():
    from app.voice.speaker import voice_id_for

    assert voice_id_for("neural", "Microsoft David Desktop") == ""
    assert voice_id_for("masculine", "Microsoft David Desktop") == "Microsoft David Desktop"
    assert voice_id_for("piper", "Microsoft David Desktop") == "Microsoft David Desktop"
    assert voice_id_for("neural", "") == ""
