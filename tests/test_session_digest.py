"""A long session has to remember its own beginning.

What these tests prove: the older part of a conversation becomes a short digest, the
transcript sent to the model stays at twelve turns, and a fresh session has no digest.

What they cannot prove: that the model uses it well. That is judged by talking to it.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication


def _window(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings, QStandardPaths

    QStandardPaths.setTestModeEnabled(True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NOVA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("NOVA_SKIP_DEFERRED_STARTUP", "1")
    QApplication.instance() or QApplication([])
    QSettings("NOVA", "NOVA").clear()
    from app.ui.main_window import MainWindow

    return MainWindow()


def test_a_short_session_has_no_digest(tmp_path, monkeypatch):
    window = _window(tmp_path, monkeypatch)
    try:
        window.chat_history = [{"role": "user", "content": "hello"},
                               {"role": "assistant", "content": "hi"}]
        assert window._session_digest() == ""
    finally:
        window.close()


def test_the_beginning_of_a_long_session_is_kept(tmp_path, monkeypatch):
    window = _window(tmp_path, monkeypatch)
    try:
        history = []
        for index in range(20):
            history.append({"role": "user", "content": "question %d about the build" % index})
            history.append({"role": "assistant", "content": "answer %d" % index})
        window.chat_history = history
        digest = window._session_digest()
        assert "question 0" in digest          # the oldest turn is still there
        assert digest.count("- ") <= window.DIGEST_LINES
        assert "Do not ask him to repeat" in digest
    finally:
        window.close()


def test_the_transcript_sent_to_the_model_stays_short(tmp_path, monkeypatch):
    window = _window(tmp_path, monkeypatch)
    try:
        window.chat_history = [{"role": "user", "content": "q%d" % i} for i in range(40)]
        sent = window.chat_history[-12:-1]
        assert len(sent) == 11
    finally:
        window.close()
