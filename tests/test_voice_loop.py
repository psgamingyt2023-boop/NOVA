"""The real listener loop, driven by a scripted microphone.

There is no microphone in this sandbox, so the loop is fed frames instead: the
same code that runs on his PC, with the clock and the audio under the test's
control. That is what makes it possible to check the three things he complained
about without his machine.
"""

from __future__ import annotations

import collections
import time
from types import SimpleNamespace

import numpy as np
import pytest

from ultron import ultron_desktop


class StopLoop(Exception):
    """The scripted microphone ran out of frames."""


class Clock:
    """A clock that moves 80 ms per frame, so silence has a duration in a test."""

    def __init__(self, start: float = 1000.0) -> None:
        self.t = start

    def time(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds

    def strftime(self, *_a, **_k) -> str:
        return ""

    def localtime(self, *_a, **_k):  # noqa: ANN201
        return None


class Stream:
    def __init__(self, clock: Clock, levels: list[int]) -> None:
        self.clock = clock
        self.levels = list(levels)
        self.reads = 0

    def read(self, frames: int):  # noqa: ANN201
        if not self.levels:
            raise StopLoop
        level = self.levels.pop(0)
        self.clock.t += 0.08
        self.reads += 1
        return (np.full((frames, 1), level, dtype=np.int16),)


class Mouth:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.last_spoke = 0.0
        self.said: collections.deque = collections.deque(maxlen=8)
        self.spoken: list[str] = []
        self.speaking_until = 0.0

    @property
    def speaking(self) -> bool:
        return self.clock.t < self.speaking_until

    def say(self, text: str) -> None:
        self.spoken.append(text)
        self.last_spoke = self.clock.t

    def stop(self) -> None:
        self.speaking_until = 0.0

    def echo(self, _heard: str) -> bool:
        return False


class Brain:
    def __init__(self) -> None:
        self.asked: list[str] = []

    def ask(self, text: str) -> None:
        self.asked.append(text)


class App:
    def __init__(self, mouth: Mouth) -> None:
        self.s = {"listening": True, "mic": "", "follow_up_s": 8, "pause_s": 1.1, "wake_threshold": 0.5}
        self.mouth = mouth
        self.conversing = False
        self.ptt_wanted = False
        self.hud_listening = False
        self.level = 0.0
        self.states: list[str] = []
        self.brain = Brain()

    def set_state(self, state: str) -> None:
        self.states.append(state)


class Stt:
    """Hands back the sentences the test wrote, in order."""

    def __init__(self, texts: list[str]) -> None:
        self.texts = list(texts)

    def transcribe(self, _audio, **_kwargs):  # noqa: ANN201
        text = self.texts.pop(0) if self.texts else ""
        return ([SimpleNamespace(text=text)], None)


@pytest.fixture()
def rig(monkeypatch: pytest.MonkeyPatch):
    clock = Clock()
    monkeypatch.setattr(ultron_desktop, "time", clock)
    mouth = Mouth(clock)
    app = App(mouth)
    ears = ultron_desktop.Ears(app)  # type: ignore[arg-type]
    monkeypatch.setattr(ultron_desktop.voice_id, "is_owner", lambda _audio: True)
    monkeypatch.setattr(ultron_desktop, "owner_voice", lambda _audio: True)
    monkeypatch.setattr(ultron_desktop, "_LEARN", __import__("re").compile(r"$^"))
    return clock, mouth, app, ears


SILENCE = 50
SPEECH = 2000


def wake_burst() -> list[int]:
    """Loud enough to be a burst, then the six quiet frames the burst reader wants."""
    return [SPEECH] * 6 + [SILENCE] * 6


def sentence(seconds: float) -> list[int]:
    return [SPEECH] * int(round(seconds / 0.08))


def silence(seconds: float) -> list[int]:
    return [SILENCE] * int(round(seconds / 0.08))


def run(ears, stream, wake, stt) -> None:
    with pytest.raises(StopLoop):
        ears._loop(stream, wake, stt)


def test_the_wake_word_opens_the_conversation_and_the_next_sentence_needs_no_wake_word(rig) -> None:
    """He says "NOVA", NOVA answers, and the next thing he says lands without it."""
    clock, mouth, app, ears = rig
    bursts = ["NOVA"]
    ultron_desktop.Ears.burst_text = staticmethod(lambda _w, _a: bursts.pop(0) if bursts else "nothing")

    levels = (
        silence(0.8)
        + wake_burst()
        + silence(2.0)           # the wake word alone: NOVA answers "Yes, sir?"
        + sentence(0.6)          # he asks his question, with no wake word
        + silence(2.4)           # he has stopped
        + silence(3.0)           # NOVA starts answering
    )
    stt = Stt(["NOVA", "what is on my screen"])

    run(ears, Stream(clock, levels), wake=None, stt=stt)
    time.sleep(0.05)

    assert mouth.spoken == ["Yes, sir?"] or mouth.spoken[0].startswith("Yes")
    assert app.brain.asked == ["what is on my screen"]


def test_a_long_answer_from_nova_does_not_close_the_window_it_opened(rig) -> None:
    """The bug he described: the listener cleared its own window while NOVA spoke.

    NOVA talks for thirty seconds - far longer than the eight second window - and
    his next sentence is still heard without the wake word.
    """
    clock, mouth, app, ears = rig
    bursts = ["NOVA"]
    ultron_desktop.Ears.burst_text = staticmethod(lambda _w, _a: bursts.pop(0) if bursts else "nothing")

    levels = silence(0.8) + wake_burst() + silence(2.0)
    stt = Stt(["NOVA", "and what about the weekend"])
    stream = Stream(clock, levels)

    # Drive the first exchange by hand so the answer's length is under the test's control.
    ears._hear(stream, stt, [np.full(1280, SPEECH, dtype=np.int16)], 300.0, wake_word=True)
    mouth.speaking_until = clock.t + 30.0
    stream.levels += silence(30.0) + sentence(0.6) + silence(2.4) + silence(3.0)

    run(ears, stream, wake=None, stt=stt)
    time.sleep(0.05)

    assert app.brain.asked == ["and what about the weekend"]
    # And the orb says the conversation is still open once NOVA stops talking, rather
    # than dropping straight to idle as it did when the window was counted from the
    # last spoken sentence.
    assert "follow" in app.states


def test_the_window_grows_with_each_exchange(rig) -> None:
    """Ten seconds after his last sentence, a second exchange still lands; a flat
    eight second window would have closed by then."""
    clock, mouth, app, ears = rig
    bursts = ["NOVA"]
    ultron_desktop.Ears.burst_text = staticmethod(lambda _w, _a: bursts.pop(0) if bursts else "nothing")

    levels = (
        silence(0.8)
        + wake_burst()
        + silence(2.0)          # "NOVA" alone, NOVA answers
        + sentence(0.6) + silence(2.4)   # first exchange: the window grows
        + silence(10.0)                  # longer than the base window
        + sentence(0.6) + silence(2.4)   # second exchange, no wake word
        + silence(3.0)
    )
    stt = Stt(["NOVA", "one", "two"])

    run(ears, Stream(clock, levels), wake=None, stt=stt)
    time.sleep(0.05)

    assert app.brain.asked == ["one", "two"]


def test_after_the_window_closes_he_needs_the_wake_word_again(rig) -> None:
    clock, mouth, app, ears = rig
    bursts = ["NOVA"]
    ultron_desktop.Ears.burst_text = staticmethod(lambda _w, _a: bursts.pop(0) if bursts else "nothing")

    levels = silence(0.8) + wake_burst() + silence(2.0)
    levels += sentence(0.6) + silence(2.4)
    levels += silence(60.0)   # well past any window
    levels += wake_burst()    # he talks without the wake word
    stt = Stt(["NOVA", "first sentence"])

    run(ears, Stream(clock, levels), wake=None, stt=stt)
    time.sleep(0.05)

    assert app.brain.asked == ["first sentence"]
