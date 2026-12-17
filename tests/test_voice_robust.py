"""Stopped means quiet, and the wake word does not fire on ordinary speech."""
from app.voice.listener import VoiceListener, WakeGate


class FakeWorker:
    def __init__(self, running=True):
        self.running = running
        self.cancelled = False

    def isRunning(self):
        return self.running

    def cancel(self):
        self.cancelled = True


def test_a_slow_answer_after_stop_is_not_spoken():
    from tests.test_ui_render import _open_window

    app, window = _open_window()
    try:
        spoken = []
        window.speak = lambda text: spoken.append(text)
        worker = FakeWorker()
        window.fast_worker = worker
        window.speak_replies.setChecked(True)

        window.stop_current_work()
        assert worker.cancelled is True
        assert getattr(worker, "suppressed", False) is True

        # The model finishes anyway, half a minute later.
        window.on_fast_completed("Groq", "Here is the long answer he interrupted.")
        assert spoken == []
        assert "Stopped" in window.status.text()
        assert "interrupted" in window.chat_view.toPlainText()
    finally:
        window.close()
        app.processEvents()


def test_a_normal_answer_is_still_spoken():
    from tests.test_ui_render import _open_window

    app, window = _open_window()
    try:
        spoken = []
        window.speak = lambda text: spoken.append(text)
        window.fast_worker = FakeWorker()
        window.speak_replies.setChecked(True)
        window.on_fast_completed("Groq", "Two items left, sir.")
        assert spoken == ["Two items left, sir."]
    finally:
        window.close()
        app.processEvents()


def _listener():
    listener = VoiceListener(model_path="/nonexistent")
    listener.gate = WakeGate(window_seconds=60.0)
    return listener


def test_ordinary_speech_does_not_wake_it():
    listener = _listener()
    woken = []
    listener.wake_detected.connect(woken.append)
    for line in ("noah said he will call later", "i said no to that",
                 "nova is a star that explodes", "hey, no"):
        listener.handle_phrase(line)
    assert woken == []


def test_the_wake_phrase_does_wake_it():
    listener = _listener()
    woken = []
    listener.wake_detected.connect(woken.append)
    assert listener.handle_phrase("hey nova") is True
    assert woken == [False]


def test_the_wake_phrase_with_a_request_after_it_still_wakes():
    listener = _listener()
    commands = []
    listener.command_recognized.connect(commands.append)
    listener.handle_phrase("hey nova what's left")
    # The recogniser strips punctuation, so the command arrives without the apostrophe.
    assert commands == ["what s left"]
