"""Two things that made NOVA stop hearing him, at the level they happened.

He reported: "if i say hey nova then it says yes sir how may i help you and then stops
taking my voice", and "it dosent listen correctly like if i say google chrome it listens
voovle mrome". Both are in the listener's own state machine, not in the model:

  * the wake branch wiped the general recogniser's buffer, so a command said in the same
    breath as the wake word was decoded from a cut-off start;
  * NOVA's own voice suppressed the microphone, and if the "it stopped talking" signal
    never arrived, that suppression never ended.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.voice.listener import VoiceListener


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _listener(clock=None):
    return VoiceListener("/nonexistent", clock=clock or _Clock())


def test_a_command_said_with_the_wake_word_comes_through_whole():
    listener = _listener()
    heard = []
    listener.command_recognized.connect(heard.append)
    listener.wake_detected.connect(lambda has_command: heard.append("wake:" + str(has_command)))

    listener.handle_phrase("hey nova open google chrome")
    assert heard == ["wake:True", "open google chrome"]


def test_speech_suppression_expires_even_if_nobody_says_it_ended():
    clock = _Clock()
    listener = _listener(clock)
    listener.set_speech_active(True)
    assert listener.speech_suppressed() is True

    # The "speech finished" signal never comes. It must not deafen the listener.
    clock.now += listener.SPEECH_SUPPRESSION_LIMIT_SECONDS + 1
    assert listener.speech_suppressed() is False


def test_speech_ending_early_still_ends_the_suppression():
    clock = _Clock()
    listener = _listener(clock)
    listener.set_speech_active(True)
    clock.now += 2
    listener.set_speech_active(False)
    assert listener.speech_suppressed() is False


def test_there_is_only_one_recogniser_and_it_cannot_lie_about_the_wake_word():
    """A recogniser restricted to one phrase can only answer with that phrase.

    That was the second recogniser's whole job, and on real room audio it is how almost
    everything came back as the wake word. The wake word is now read out of the ordinary
    recogniser's own words, so a phrase that is not in the audio cannot wake it.
    """
    import inspect

    from app.voice import listener as listener_module

    source = inspect.getsource(listener_module.VoiceListener.run)
    assert "wake_recognizer" not in source
    assert "PartialResult" in source


def test_a_voice_that_cannot_start_does_not_leave_the_microphone_quiet(monkeypatch):
    """The exact path of "it greets me and then stops hearing me"."""
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication

    from app.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    QStandardPaths.setTestModeEnabled(True)
    window = MainWindow()
    try:
        window.chat_history = []
        window._save_chat = lambda: None
        states = []

        class _Listener:
            def isRunning(self):
                return True

            def set_speech_active(self, active, text=""):
                states.append(bool(active))

        window.voice_worker = _Listener()

        class _BrokenSpeech:
            def __init__(self, *a, **k):
                raise RuntimeError("no audio device")

        monkeypatch.setattr("app.ui.main_window.SpeechWorker", _BrokenSpeech)
        window._start_speaking("Haan?")

        # It asked the microphone to go quiet, and then took that back itself.
        assert states == [True, False]
        assert window.speech_worker is None
    finally:
        window.close()
        app.processEvents()


def test_a_speech_failure_ends_the_quiet_too(monkeypatch):
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication

    from app.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    QStandardPaths.setTestModeEnabled(True)
    window = MainWindow()
    try:
        window.chat_history = []
        window._save_chat = lambda: None
        states = []

        class _Listener:
            def isRunning(self):
                return True

            def set_speech_active(self, active, text=""):
                states.append(bool(active))

        window.voice_worker = _Listener()
        window.speech_worker = None
        window.on_speech_failed("the voice could not play")
        assert states[-1] is False
    finally:
        window.close()
        app.processEvents()


def test_a_command_spoken_over_the_greeting_is_taken_not_dropped():
    """He says "hey nova open chrome" in one breath; NOVA answers "Haan?" over him."""
    clock = _Clock()
    listener = _listener(clock)
    heard = []
    cut = []
    listener.command_recognized.connect(heard.append)
    listener.barge_in.connect(cut.append)

    listener.handle_phrase("hey nova")              # wake only, no command yet
    listener.set_speech_active(True, "Haan?")       # NOVA starts answering
    result = listener.handle_while_speaking("open google chrome")

    assert result == "command"
    assert heard == ["open google chrome"]
    assert cut == ["command"]


def test_nova_hearing_its_own_line_is_not_a_command():
    listener = _listener()
    heard = []
    listener.command_recognized.connect(heard.append)
    listener.handle_phrase("hey nova")
    listener.set_speech_active(True, "Haan, main sun raha hoon, kya karna hai?")
    assert listener.handle_while_speaking("main sun raha hoon") == ""
    assert heard == []


def test_a_command_with_no_window_open_is_still_ignored_while_speaking():
    listener = _listener()
    heard = []
    listener.command_recognized.connect(heard.append)
    listener.set_speech_active(True, "Your downloads folder has twelve files.")
    assert listener.handle_while_speaking("open google chrome") == ""
    assert heard == []


def test_the_wake_word_inside_a_sentence_does_not_greet_again():
    listener = _listener()
    greetings = []
    heard = []
    listener.wake_detected.connect(lambda has_command: greetings.append(has_command))
    listener.command_recognized.connect(heard.append)

    listener.handle_phrase("hey nova")                  # the greeting he expects
    assert greetings == [False]

    # He says the wake word again inside his sentence while the window is open.
    listener.handle_phrase("hey nova open chrome")
    assert greetings == [False]                          # not greeted a second time
    assert heard == ["open chrome"]
