"""Talking over NOVA: the stop phrase and the wake word cut the voice off."""
from app.voice.listener import VoiceListener, WakeGate


def _listener():
    listener = VoiceListener(model_path="/nonexistent")
    # A gate whose window does not depend on real time.
    listener.gate = WakeGate(window_seconds=60.0)
    return listener


def test_the_stop_phrase_cuts_the_voice_off():
    listener = _listener()
    events, commands = [], []
    listener.barge_in.connect(events.append)
    listener.command_recognized.connect(commands.append)
    listener.set_speech_active(True)

    assert listener.handle_while_speaking("nova stop") == "stop"
    assert events == ["stop"]
    assert commands == ["nova stop"]


def test_the_wake_word_cuts_the_voice_off_and_opens_the_window():
    listener = _listener()
    events = []
    listener.barge_in.connect(events.append)
    listener.set_speech_active(True)

    assert listener.handle_while_speaking("hey nova") == "wake"
    assert events == ["wake"]
    assert listener.gate.is_awake() is True


def test_ordinary_speech_while_nova_talks_is_ignored():
    """NOVA hearing itself, or the room, must not stop a sentence halfway."""
    listener = _listener()
    events = []
    listener.barge_in.connect(events.append)
    listener.set_speech_active(True)

    assert listener.handle_while_speaking("and the second file was moved") == ""
    assert listener.handle_while_speaking("") == ""
    assert events == []


def test_a_misspelled_wake_word_still_barges_in():
    listener = _listener()
    events = []
    listener.barge_in.connect(events.append)
    assert listener.handle_while_speaking("hey noba") == "wake"
    assert events == ["wake"]


def test_barge_in_stops_speech_and_drops_the_queued_line(tmp_path, monkeypatch):
    from tests.test_ui_render import _open_window

    app, window = _open_window()
    try:
        stopped = []

        class FakeSpeech:
            def isRunning(self):
                return True

            def stop(self):
                stopped.append(True)

        window.speech_worker = FakeSpeech()
        window._speech_queue = ["something he has already talked over"]
        assert window.on_voice_barge_in("wake") is True
        assert stopped == [True]
        assert window._speech_queue == []
    finally:
        window.close()
        app.processEvents()
