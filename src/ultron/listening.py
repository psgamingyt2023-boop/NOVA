"""When a sentence is over, and how long the conversation stays open.

Two small rules, in one place, because they are the whole difference between an
assistant that keeps up and one that cuts him off mid-sentence and makes him say
"Hey NOVA" again.

Nothing here touches audio or a microphone: both classes take the current time as
an argument, so a scripted microphone can drive the real listener loop in a test.
"""

from __future__ import annotations

#: Silence after his last word before the sentence is taken as finished. Long
#: enough to sit through a pause for thought, short enough not to feel slow.
DEFAULT_PAUSE_S = 1.6

#: Whatever the setting says, never end a sentence sooner than this.
MIN_PAUSE_S = 1.4

#: With no voice at all, stop waiting and answer.
DEFAULT_GIVE_UP_S = 5.0

#: One sentence, at the outside. A stuck microphone must not record forever.
DEFAULT_MAX_S = 60.0

#: How long the conversation stays open after NOVA has answered.
DEFAULT_FOLLOW_S = 8.0

#: Each exchange in a row makes the next window longer, up to the cap: a
#: conversation that is clearly going somewhere should not be interrupted by a
#: clock, and a stray sentence should not leave the microphone open all evening.
DEFAULT_GROWTH = 1.6
DEFAULT_FOLLOW_CAP_S = 45.0


class EndOfSpeech:
    """Decides when he has stopped talking.

    ``heard`` returns:
      "keep"    - still listening
      "done"    - he has stopped; transcribe what was recorded
      "nothing" - nobody said anything; the caller answers the wake word instead
    """

    def __init__(
        self,
        pause_s: float = DEFAULT_PAUSE_S,
        give_up_s: float = DEFAULT_GIVE_UP_S,
        max_s: float = DEFAULT_MAX_S,
    ) -> None:
        self.pause_s = max(MIN_PAUSE_S, float(pause_s))
        self.give_up_s = float(give_up_s)
        self.max_s = float(max_s)
        self.started = 0.0
        self.last_voice = 0.0
        self.voiced = False

    def start(self, now: float) -> None:
        self.started = now
        self.last_voice = now
        self.voiced = False

    def heard(self, level: float, threshold: float, now: float) -> str:
        if level > threshold:
            self.voiced = True
            self.last_voice = now
        if now - self.started >= self.max_s:
            return "done"
        if self.voiced and now - self.last_voice >= self.pause_s:
            return "done"
        if not self.voiced and now - self.started >= self.give_up_s:
            return "nothing"
        return "keep"


class ConversationWindow:
    """How long NOVA keeps listening for the next thing he says.

    Opened when the wake word lands (or push-to-talk is used), held while he is
    talking and while NOVA itself is speaking, and lengthened by each exchange.
    That is what makes "and what about tomorrow?" work without the wake word, and
    what stops NOVA's own answer from closing the window it was given.
    """

    def __init__(
        self,
        base_s: float = DEFAULT_FOLLOW_S,
        growth: float = DEFAULT_GROWTH,
        cap_s: float = DEFAULT_FOLLOW_CAP_S,
    ) -> None:
        self.base_s = float(base_s)
        self.growth = float(growth)
        self.cap_s = float(cap_s)
        self.budget = self.base_s
        self.touched = 0.0
        self.open = False

    def start(self, now: float) -> None:
        """The wake word landed: a fresh conversation, at the base length."""
        self.budget = self.base_s
        self.touched = now
        self.open = True

    def extend(self, now: float) -> None:
        """An exchange just finished: the next window is longer."""
        self.budget = min(self.cap_s, self.budget * self.growth)
        self.touched = now
        self.open = True

    def hold(self, now: float) -> None:
        """He is talking, or NOVA is: the window must not run out underneath it."""
        if self.open:
            self.touched = now

    def close(self) -> None:
        self.open = False
        self.budget = self.base_s

    def seconds_left(self, now: float) -> float:
        if not self.open:
            return 0.0
        return max(0.0, self.budget - (now - self.touched))

    def is_open(self, now: float) -> bool:
        return self.open and self.seconds_left(now) > 0
