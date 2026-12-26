"""The voice path: wake word, answer, and the reply actually being spoken.

The defect this covers: NOVA said "Haan?" the moment the wake word fired, the
answer arrived while that was still playing, and speak() returned without a word
because a worker was already running. It listened, it answered in the chat, and
it never said anything, which reads as a dead assistant.
"""
import time

import pytest

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication

from app.ui.main_window import MainWindow


class _Signal:
    def __init__(self):
        self._slots = []

    def connect(self, slot):
        self._slots.append(slot)

    def emit(self, *args):
        for slot in list(self._slots):
            slot(*args)


class FakeSpeechWorker:
    """Stands in for the real QThread: records what it was asked to say."""

    instances = []

    def __init__(self, text, preference, parent=None, voice_id=""):
        self.text = text
        self.voice_id = voice_id
        self.failed = _Signal()
        self.fell_back = _Signal()
        self.finished = _Signal()
        self.stopped = False
        self.running = True
        FakeSpeechWorker.instances.append(self)

    def isRunning(self):
        return self.running

    def start(self):
        pass

    def stop(self):
        self.stopped = True

    def finish(self):
        self.running = False
        self.finished.emit()


@pytest.fixture()
def window(monkeypatch):
    from app.ui import main_window as main_window_module

    FakeSpeechWorker.instances = []
    monkeypatch.setattr(main_window_module, "SpeechWorker", FakeSpeechWorker)
    app = QApplication.instance() or QApplication([])
    QStandardPaths.setTestModeEnabled(True)
    win = MainWindow()
    win.resize(1040, 740)
    win.show()
    app.processEvents()
    win._app = app
    try:
        yield win
    finally:
        win.close()
        app.processEvents()


def _said():
    return [worker.text for worker in FakeSpeechWorker.instances]


def test_the_answer_is_spoken_after_the_wake_acknowledgement(window):
    window.speak("Haan?")                       # the wake acknowledgement
    window.speak("It is half past four, Sir.")  # the answer, while that plays
    assert _said() == ["Haan?"], "the answer was spoken over the acknowledgement"

    FakeSpeechWorker.instances[0].finish()
    assert _said() == ["Haan?", "It is half past four, Sir."]


def test_a_newer_answer_replaces_one_that_was_never_heard(window):
    window.speak("Haan?")
    window.speak("first answer")
    window.speak("second answer")
    FakeSpeechWorker.instances[0].finish()
    assert _said() == ["Haan?", "second answer"]
    assert window._speech_queue == []


def test_a_stuck_voice_is_stopped_and_the_next_reply_still_plays(window):
    window.speak("Haan?")
    stuck = FakeSpeechWorker.instances[0]
    window.speak("the answer")
    assert _said() == ["Haan?"]

    window._speech_deadline = time.monotonic() - 1
    window._check_speech_watchdog()
    assert stuck.stopped, "an overrunning voice was never asked to stop"

    window._speech_deadline = time.monotonic() - 20
    window._check_speech_watchdog()
    assert _said() == ["Haan?", "the answer"], "a stuck voice silenced the next reply"


def test_an_empty_line_is_never_spoken(window):
    window.speak("   ")
    assert _said() == []


def test_a_local_command_speaks_what_actually_happened(window, monkeypatch):
    """The sentence has to come from the action, not from the fact that he spoke.

    This test used to expect a canned "Opening Notepad." spoken whether or not the
    action ran, which is exactly how NOVA came to report a task it had not done.
    """
    from app.ui import main_window as main_window_module

    monkeypatch.setattr(main_window_module, "parse_automation_command", lambda text: None)
    monkeypatch.setattr(main_window_module, "parse_local_command", lambda text: "notepad")
    opened = []
    monkeypatch.setattr(window, "run_local_action",
                        lambda target: opened.append(target) or "Opening Notepad.")
    window.speak_replies.setChecked(True)

    window.on_voice_command("open notepad")
    assert opened == ["notepad"]
    assert _said() == ["Opening Notepad."]


def test_a_local_command_that_fails_says_nothing_was_opened(window, monkeypatch):
    from app.ui import main_window as main_window_module

    monkeypatch.setattr(main_window_module, "parse_automation_command", lambda text: None)
    monkeypatch.setattr(main_window_module, "parse_local_command", lambda text: "notepad")
    monkeypatch.setattr(window, "run_local_action", lambda target: None)
    window.speak_replies.setChecked(True)

    window.on_voice_command("open notepad")
    assert _said() == ["I could not open that, sir. Nothing was opened."]


def test_a_spoken_question_goes_through_the_chat(window, monkeypatch):
    from app.ui import main_window as main_window_module

    monkeypatch.setattr(main_window_module, "parse_automation_command", lambda text: None)
    monkeypatch.setattr(main_window_module, "parse_local_command", lambda text: None)
    sent = []
    monkeypatch.setattr(window, "send_chat", lambda: sent.append(window.chat_input.text()))

    window.on_voice_command("what is on my calendar today")
    assert sent == ["what is on my calendar today"]
    assert window.tabs.currentWidget() is window.assistant_page
    assert window.chat_tab.isVisible()


def test_the_wake_word_says_one_short_word_and_nothing_else(window):
    window.on_voice_wake(command_in_same_phrase=False)
    assert _said() == ["Haan?"]
    assert window.orb_status_label.text().startswith("LISTENING")


def test_a_misheard_app_name_is_repeated_back_not_acted_on(window, monkeypatch):
    """He says "open telegram", the mic hears "open too". The old path handed that to
    the model, which answered confidently; now NOVA says what it heard."""
    from app.ui import main_window as main_window_module

    monkeypatch.setattr(main_window_module, "parse_automation_command", lambda text: None)
    monkeypatch.setattr(main_window_module, "parse_local_command", lambda text: None)
    monkeypatch.setattr(window, "open_installed_app", lambda name: None)
    sent = []
    monkeypatch.setattr(window, "send_chat", lambda: sent.append("sent"))
    window.speak_replies.setChecked(True)

    window.on_voice_command("open too")
    assert sent == []                      # it never reached the model
    said = " ".join(window.chat_view.toPlainText().split())
    assert "I heard" in said and "open too" in said
