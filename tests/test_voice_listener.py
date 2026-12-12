from app.voice.listener import (
    AWAKE_WINDOW_SECONDS, WakeGate, is_stop_phrase, is_wake_phrase, wake_pattern,
    wake_variants,
)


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
    clock.now += 11.0
    assert gate.is_awake()
    clock.now += 2.0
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


def test_a_delivered_command_closes_the_window():
    clock = _Clock()
    gate = WakeGate(window_seconds=10, clock=clock)
    gate.wake()
    assert gate.is_awake()
    gate.consume()
    assert not gate.is_awake()
    clock.now += 1.0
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
