"""Two ways NOVA went quiet on him, both fixed here.

"it sometimes either replies very very late or dont reply" had two causes in the code:
a message that arrived while a request was in flight was dropped without a word, and a
failed request was written into the chat but never spoken - which, for a voice command,
is silence.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NOVA_SKIP_DEFERRED_STARTUP", "1")

from app.core.resilience import spoken_failure


def test_a_missing_key_is_said_out_loud():
    said = spoken_failure("No AI engine configured: no api key")
    assert said.startswith("No AI key is set up yet")
    assert "Groq" in said


def test_an_unknown_failure_still_says_something_short():
    said = spoken_failure("weird internal state", "Something odd happened here. Details "
                                                 "follow in the log.")
    assert said == "Something odd happened here."


def test_nothing_at_all_still_produces_a_sentence():
    assert spoken_failure("", "") == "That did not work, sir."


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
    window.show()
    app.processEvents()
    return app, window


def test_a_question_while_busy_is_kept_not_dropped():
    app, window = _window()
    try:
        class _Busy:
            def isRunning(self):
                return True

        window.ai_worker = _Busy()
        window.chat_input.setText("what is the weather")
        window.send_chat()
        app.processEvents()

        assert window._pending_prompt == "what is the weather"
        assert "One moment" in window.chat_view.toPlainText()

        # When the busy one finishes, the queued question is taken up, not lost.
        window.ai_worker = None
        taken = window._take_next_prompt()
        app.processEvents()
        assert taken == "what is the weather"
        assert window._pending_prompt is None
    finally:
        window.close()
        app.processEvents()


def test_a_failed_request_is_spoken_and_does_not_leave_him_waiting():
    app, window = _window()
    try:
        spoken = []
        window.speak = spoken.append
        window.speak_replies.setChecked(True)
        window.on_ai_failed("No AI engine configured: no api key")
        app.processEvents()
        assert spoken and "No AI key is set up yet" in spoken[0]
        assert window.home_state.text() == "No AI key is set up yet." or \
            "No AI key" in window.home_state.text()
    finally:
        window.close()
        app.processEvents()
