"""Spoken approval: NOVA asks out loud, and only a confirm can be answered.

Two rules this module holds to, because they are the ones that matter:

1. A spoken yes answers a *confirm*. It can never turn a deny into an allow: if
   the safety floor refused the action, this module refuses it without asking.
   A voice is easy to fake with a television in the room, so it is not a way
   around the floor.
2. Anything that is not a clear yes or no defaults to no, and the question is
   asked once more rather than assumed. Silence is a no.
"""
from __future__ import annotations

import re
from typing import Callable, Optional

YES_WORDS = (
    "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "affirmative", "confirm",
    "confirmed", "allow", "approve", "approved", "do it", "go ahead", "go for it",
    "proceed", "continue", "haan", "han", "ha", "bilkul", "theek hai", "kar do",
    "kardo", "chalo",
)
NO_WORDS = (
    "no", "nope", "nah", "naw", "negative", "cancel", "stop", "abort", "deny",
    "denied", "don't", "dont", "do not", "never", "not now", "nahi", "nahin",
    "na", "mat karo", "ruko", "ruk jao", "chhodo", "band karo",
)
UNCLEAR = "unclear"


def parse_yes_no(text: str) -> str:
    """yes, no, or unclear. A mixed answer ('no, do it') is unclear, not a yes."""
    value = " ".join(str(text or "").lower().replace("\u2019", "'").split())
    if not value:
        return UNCLEAR
    value = re.sub(r"[^a-z' ]+", " ", value).strip()

    def yes_without_negation(word: str) -> bool:
        # "don't do it" and "no, do it" are not a yes: a yes tucked behind a
        # negation is a contradiction, and a contradiction is a no.
        for match in re.finditer(rf"\b{re.escape(word)}\b", value):
            prefix = value[max(0, match.start() - 8):match.start()]
            if not re.search(r"(don't|dont|do not|not|no)\s*$", prefix):
                return True
        return False

    said_yes = any(yes_without_negation(word) for word in YES_WORDS)
    said_no = any(re.search(rf"\b{re.escape(word)}\b", value) for word in NO_WORDS)
    if said_yes and said_no:
        return UNCLEAR
    if said_no:
        return "no"
    if said_yes:
        return "yes"
    return UNCLEAR


class SpokenApproval:
    """Ask out loud, listen for a clear answer, default to no."""

    def __init__(self, speak: Callable[[str], None],
                 listen: Callable[[float], Optional[str]],
                 audit=None, timeout: float = 8.0, attempts: int = 2) -> None:
        self.speak = speak
        self.listen = listen
        self.audit = audit
        self.timeout = float(timeout)
        self.attempts = max(1, int(attempts))

    # -- the public call ---------------------------------------------------
    def confirm(self, action: str, target: str = "", risk: str = "sensitive",
                verdict=None) -> bool:
        """True only when the user clearly said yes to this exact action."""
        if verdict is not None and getattr(verdict, "denied", False):
            self._audit(action, target, "deny", "a spoken yes cannot widen the safety floor")
            self.speak("No, Sir. That one is blocked, and saying yes cannot allow it.")
            return False

        question = self._question(action, target)
        for attempt in range(self.attempts):
            self.speak(question if attempt == 0 else "I did not catch that, Sir. Yes or no?")
            answer = self._listen_once()
            decision = parse_yes_no(answer)
            if decision == "yes":
                self._audit(action, target, "confirm", f"spoken yes: {str(answer)[:80]}")
                return True
            if decision == "no":
                self._audit(action, target, "deny", f"spoken no: {str(answer)[:80]}")
                self.speak("Understood, Sir. I will not do it.")
                return False
        self._audit(action, target, "deny", "no clear answer, so it was not allowed")
        self.speak("I did not get a clear yes, Sir, so I have not done it.")
        return False

    # -- internals ---------------------------------------------------------
    @staticmethod
    def _question(action: str, target: str) -> str:
        what = str(action or "this action").replace("_", " ")
        where = f" on {target}" if target else ""
        return f"Sir, shall I {what}{where}? Say yes or no."

    def _listen_once(self) -> Optional[str]:
        try:
            return self.listen(self.timeout)
        except Exception:                                    # noqa: BLE001
            return None

    def _audit(self, action: str, target: str, decision: str, detail: str) -> None:
        if self.audit is None:
            return
        try:
            self.audit.record(action=action, target=target, decision=decision,
                              route="spoken", detail=detail,
                              ok=(decision == "confirm"))
        except Exception:                                    # noqa: BLE001
            pass


def spoken_confirm(verdict, speak, listen, audit=None, timeout: float = 8.0) -> bool:
    """Answer one safety verdict out loud. Deny stays denied."""
    return SpokenApproval(speak, listen, audit=audit, timeout=timeout).confirm(
        action=getattr(verdict, "target", "") or "this action",
        target="",
        verdict=verdict,
    )
