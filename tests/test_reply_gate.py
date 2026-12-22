"""A question must never be dropped in silence.

send_chat read a key that provider_status does not return, so it raised KeyError and the
question vanished - no answer, no error, nothing. That is "it sometimes does not reply at
all", and it also means a brain on this PC could never be reached.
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
    window.chat_history = []
    window.chat_view.clear()
    window._save_chat = lambda: None
    window.speak = lambda text: None
    window._task_speak = lambda text: None
    return app, window


def _status(**overrides):
    base = {"cloud_configured": False, "claude_configured": False,
            "gemini_configured": False, "openai_configured": False,
            "groq_configured": False, "openrouter_configured": False,
            "local_brain_ready": False, "local_llama_available": False}
    base.update(overrides)
    return base


def test_a_local_brain_answers_with_no_key_and_no_consent_prompt(monkeypatch):
    app, window = _window()
    try:
        started = []
        monkeypatch.setattr("app.ui.main_window.provider_status",
                            lambda: _status(local_brain_ready=True))
        monkeypatch.setattr(window, "_ensure_cloud_consent",
                            lambda: (_ for _ in ()).throw(AssertionError("asked for consent")))
        class _Worker:
            def __init__(self, *args, **kwargs):
                self.completed = _Signal()
                self.failed = _Signal()
                self.finished = _Signal()
                self.delta = _Signal()

            def start(self):
                started.append(1)

        class _Signal:
            def connect(self, slot):
                return None

        monkeypatch.setattr("app.ui.main_window.AIRequestWorker", _Worker)
        monkeypatch.setattr("app.ui.main_window.FastChatWorker", _Worker)
        window.chat_input.setText("what is a good name for a dog")
        window.send_chat()
        app.processEvents()
        assert started, "the question never reached a worker"
    finally:
        window.close()
        app.processEvents()


def test_nothing_to_answer_with_is_said_out_loud_not_swallowed(monkeypatch):
    app, window = _window()
    try:
        spoken = []
        window.speak = spoken.append
        window.speak_replies.setChecked(True)
        monkeypatch.setattr("app.ui.main_window.provider_status", lambda: _status())
        window.chat_input.setText("what is a good name for a dog")
        window.send_chat()
        app.processEvents()
        text = window.chat_view.toPlainText()
        assert "I need a brain before I can answer" in text
        assert "console.groq.com/keys" in text, "he needs to know where the free key is"
        assert spoken and "free Groq key" in spoken[-1]
    finally:
        window.close()
        app.processEvents()


def test_the_status_dict_this_window_reads_is_the_one_providers_returns():
    """The bug was a key that did not exist. Hold the two together."""
    from app.intelligence.providers import provider_status

    state = provider_status()
    for key in ("cloud_configured", "local_brain_ready", "groq_configured"):
        assert key in state


def test_a_copied_groq_key_is_already_in_the_box():
    """Copy on the web page, press Add key, press OK. No second paste."""
    from PySide6.QtWidgets import QApplication

    app, window = _window()
    try:
        clipboard = QApplication.clipboard()
        clipboard.setText("gsk_" + "a" * 52)
        assert window.clipboard_key() == "gsk_" + "a" * 52

        clipboard.setText("some other thing I copied")
        assert window.clipboard_key() == "", "only a key-shaped string is offered"
        clipboard.clear()
    finally:
        window.close()
        app.processEvents()
