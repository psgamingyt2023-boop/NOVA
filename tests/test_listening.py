"""The two listening rules: when a sentence is over, and how long the window stays open."""

from __future__ import annotations

from ultron.listening import ConversationWindow, EndOfSpeech


def test_a_pause_for_thought_does_not_end_the_sentence() -> None:
    ender = EndOfSpeech(pause_s=1.6)
    ender.start(100.0)

    for i in range(10):  # 0.8 s of speech
        assert ender.heard(2000, 500, 100.0 + i * 0.08) == "keep"
    # a 1.0 s pause, well under the rule
    assert ender.heard(80, 500, 101.0) == "keep"


def test_he_stopped_talking_ends_it() -> None:
    ender = EndOfSpeech(pause_s=1.6)
    ender.start(100.0)
    ender.heard(2000, 500, 100.5)

    assert ender.heard(80, 500, 101.9) == "keep"      # 1.4 s of silence
    assert ender.heard(80, 500, 102.2) == "done"     # past the rule


def test_a_quiet_mic_never_ends_a_sentence_sooner_than_the_floor() -> None:
    ender = EndOfSpeech(pause_s=0.2)  # a stored setting from an older build
    ender.start(100.0)
    ender.heard(2000, 500, 100.1)

    assert ender.pause_s >= 1.4
    assert ender.heard(80, 500, 101.2) == "keep"


def test_nothing_said_gives_up_instead_of_waiting_forever() -> None:
    ender = EndOfSpeech(give_up_s=5.0)
    ender.start(100.0)

    assert ender.heard(50, 500, 103.0) == "keep"
    assert ender.heard(50, 500, 105.1) == "nothing"


def test_a_stuck_mic_is_cut_off_at_the_outside() -> None:
    ender = EndOfSpeech(max_s=60.0)
    ender.start(100.0)

    for i in range(0, 59):
        assert ender.heard(2000, 500, 100.0 + i) == "keep"
    assert ender.heard(2000, 500, 160.0) == "done"


def test_the_window_opens_and_runs_out() -> None:
    window = ConversationWindow(base_s=8.0)

    window.start(100.0)
    assert window.is_open(107.0) is True
    assert window.is_open(109.0) is False


def test_each_exchange_makes_the_next_window_longer() -> None:
    window = ConversationWindow(base_s=8.0, growth=1.6, cap_s=45.0)

    window.start(100.0)
    window.extend(100.0)
    assert window.seconds_left(100.0) == 12.8
    for _ in range(10):
        window.extend(100.0)
    assert window.seconds_left(100.0) == 45.0  # capped, not endless


def test_nova_speaking_holds_the_window_instead_of_closing_it() -> None:
    """The old bug: the window was counted from NOVA's last sentence, so a long
    answer closed the window it had just been given."""
    window = ConversationWindow(base_s=8.0)
    window.start(100.0)

    for i in range(0, 300):  # 30 s of NOVA talking
        window.hold(100.0 + i * 0.1)

    assert window.is_open(130.1) is True


def test_closing_it_closes_it() -> None:
    window = ConversationWindow()
    window.start(100.0)

    window.close()

    assert window.is_open(100.1) is False
    assert window.seconds_left(100.1) == 0.0
