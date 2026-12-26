from app.voice.listener import (AWAKE_WINDOW_SECONDS, CONVERSATION_WINDOW_SECONDS,
                                VoiceListener, WakeGate, is_stop_phrase, is_wake_phrase,
                                wake_pattern, wake_variants)


def test_wake_phrase_accepts_common_vosk_spellings():
    assert is_wake_phrase("hey nova")
    assert is_wake_phrase("HEY NOAH")
    assert is_wake_phrase("hey noba")


def test_wake_phrase_rejects_unrelated_speech():
    assert not is_wake_phrase("open notepad")
    assert not is_wake_phrase("hello there")


def test_stop_phrase_still_works():
    assert is_stop_phrase("nova stop")
    assert is_stop_phrase("stop nova")


class _Clock:
    """A hand-wound monotonic clock so the window can be tested in milliseconds."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_the_spoken_acknowledgement_does_not_close_the_conversation():
    # The bug he hit: "Hey NOVA" -> "Yes, sir?" -> nothing. The window must
    # survive NOVA's own reply and start again when it stops talking.
    clock = _Clock()
    gate = WakeGate(window_seconds=AWAKE_WINDOW_SECONDS, clock=clock)
    gate.wake()
    gate.speech_started()
    clock.now += 9.0
    gate.speech_finished()
    assert gate.is_awake()
    # After an answer the conversation window runs, not the short wake window: he
    # asked for it to keep listening after it speaks, with no wake word needed.
    clock.now += 20.0
    assert gate.is_awake()
    clock.now += CONVERSATION_WINDOW_SECONDS
    assert not gate.is_awake()


def test_the_window_does_not_run_out_while_nova_is_still_speaking():
    clock = _Clock()
    gate = WakeGate(window_seconds=5, clock=clock)
    gate.wake()
    gate.speech_started()
    clock.now += 60.0
    assert gate.is_awake()
    gate.speech_finished()
    assert gate.is_awake()


def test_a_delivered_command_leaves_the_window_open():
    """It used to close here, which is why every sentence needed the wake word."""
    clock = _Clock()
    gate = WakeGate(window_seconds=10, conversation_seconds=25, clock=clock)
    gate.wake()
    assert gate.is_awake()
    gate.stay_open()
    assert gate.is_awake()
    clock.now += 20.0
    assert gate.is_awake()
    clock.now += 6.0
    assert not gate.is_awake()


def test_a_stop_word_is_the_thing_that_closes_it():
    clock = _Clock()
    gate = WakeGate(window_seconds=10, conversation_seconds=25, clock=clock)
    gate.wake()
    gate.stay_open()
    gate.consume()
    assert not gate.is_awake()


def test_speech_without_a_wake_phrase_never_opens_the_window():
    clock = _Clock()
    gate = WakeGate(window_seconds=10, clock=clock)
    gate.speech_started()
    gate.speech_finished()
    assert not gate.is_awake()


def test_wake_phrase_is_configurable():
    assert is_wake_phrase("okay computer, open notepad", "okay computer")
    assert not is_wake_phrase("hey nova", "okay computer")
    assert wake_pattern("okay computer").search("okay computer open notepad")


def test_wake_variants_cover_the_usual_mishearings():
    variants = wake_variants()
    assert "hey nova" in variants
    assert "hey noah" in variants
    assert wake_variants("jarvis") == ["jarvis"]


def test_the_whole_wake_conversation_end_to_end():
    """The exact path he hit: wake phrase, spoken ack, then the real request.

    No microphone and no Vosk: the phrases are handed straight to the same
    method the audio loop calls, and the Qt signals are read as the events the
    window would act on.
    """
    listener = VoiceListener(model_path="/nonexistent")
    events = []
    listener.wake_detected.connect(lambda has_command: events.append(("wake", has_command)))
    listener.command_recognized.connect(lambda text: events.append(("command", text)))

    # He says "Hey NOVA".
    listener.handle_phrase("hey nova")
    # The window answers out loud, which is what used to kill the loop.
    listener.set_speech_active(True)
    listener.set_speech_active(False)
    # He says what he actually wanted.
    listener.handle_phrase("open notepad")

    assert events == [("wake", False), ("command", "open notepad")]


def test_a_wake_word_and_request_in_one_breath_needs_no_second_turn():
    listener = VoiceListener(model_path="/nonexistent")
    events = []
    listener.wake_detected.connect(lambda has_command: events.append(("wake", has_command)))
    listener.command_recognized.connect(lambda text: events.append(("command", text)))
    listener.handle_phrase("hey nova what's the time")
    # Punctuation is stripped before matching, the same way the offline
    # recogniser delivers it, so the command text has no apostrophe.
    assert events == [("wake", True), ("command", "what s the time")]


def test_speech_without_a_wake_word_is_ignored():
    listener = VoiceListener(model_path="/nonexistent")
    events = []
    listener.command_recognized.connect(lambda text: events.append(text))
    listener.handle_phrase("just talking to myself")
    assert events == []


def test_stop_works_while_nova_is_speaking():
    listener = VoiceListener(model_path="/nonexistent")
    events = []
    listener.command_recognized.connect(lambda text: events.append(text))
    listener.set_speech_active(True)
    listener.handle_phrase("nova stop")
    assert events == ["nova stop"]
