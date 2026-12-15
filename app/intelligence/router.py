"""One brain, three sizes: which model answers this turn, and why.

He asked for a single brain, not a menu. So nothing in the UI asks him to choose:
every turn is routed here, on signals that cost nothing to compute, and the reason
is kept so the app can show it.

The rules are deliberately boring and readable:
  - a short greeting or a one-line command needs no reasoning: the small model.
  - anything that asks why, compares, plans, debugs or writes code: the 7B.
  - if the turn brought back something he said before, it needs the 7B to use it
    well.
  - if he corrected the last answer, this turn gets the 7B.
  - otherwise the middle model.

Routing never calls a model to decide, and it never lies about what it did: the
reason string is the same one the app prints.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

SMALL = "fast"
MIDDLE = "smart"
BIG = "big"

CODE_WORDS = {
    "code", "coding", "bug", "bugs", "error", "traceback", "exception", "function",
    "script", "python", "javascript", "typescript", "refactor", "compile", "debug",
    "regex", "api", "sql", "class", "method", "stack", "crash", "installer",
}
REASON_WORDS = {
    "why", "how", "explain", "compare", "difference", "better", "best", "plan",
    "design", "analyse", "analyze", "reason", "prove", "maths", "math", "strategy",
    "decide", "should", "worth", "tradeoff", "trade-off", "predict", "estimate",
    "summarise", "summarize", "review", "critique", "teach", "learn", "study",
}
CORRECTION_WORDS = {
    "no", "wrong", "not", "actually", "instead", "misunderstood", "again", "meant",
    "that's", "thats", "incorrect", "nope",
}
TRIVIAL = {
    "hi", "hey", "hello", "yo", "thanks", "thank", "ok", "okay", "cool", "nice",
    "hmm", "yes", "no", "stop", "wait", "huh", "sup",
}


@dataclass(frozen=True)
class Route:
    tier: str
    reason: str

    @property
    def label(self) -> str:
        return {"fast": "1.5B", "smart": "3B", "big": "7B"}.get(self.tier, self.tier)


def _words(prompt: str):
    return [word.strip(".,!?;:()[]\"'").casefold()
            for word in str(prompt or "").split() if word.strip()]


def route(prompt: str, *, retrieved: bool = False, corrected: bool = False,
          installed: Optional[Iterable[str]] = None,
          long_answer: bool = False) -> Route:
    """Which tier should answer this turn, and the sentence that explains it."""
    words = _words(prompt)
    count = len(words)
    present = set(words)
    available = list(installed) if installed is not None else [SMALL, MIDDLE, BIG]

    def pick(tier: str, reason: str) -> Route:
        for candidate in (tier, MIDDLE, SMALL):
            if candidate in available:
                if candidate != tier:
                    reason += " (fell back to the %s, the bigger one is not installed)" % candidate
                return Route(candidate, reason)
        return Route(SMALL, "no local model is installed")

    if not words:
        return pick(SMALL, "empty turn")
    if corrected:
        return pick(BIG, "he corrected the last answer, so this one needs the bigger model")
    if retrieved:
        return pick(BIG, "it found something he said before and has to use it properly")
    if present & CODE_WORDS:
        return pick(BIG, "it is about code, which the big model is much better at")
    if present & REASON_WORDS:
        return pick(BIG, "it asks why or how, which needs reasoning")
    if long_answer or count > 40:
        return pick(BIG, "a long question needs the bigger model to hold it")
    if count <= 4 and present & TRIVIAL:
        return pick(SMALL, "a short greeting, nothing to reason about")
    if count <= 6:
        return pick(SMALL, "a short turn, the small model answers it faster")
    if count <= 18:
        return pick(MIDDLE, "an ordinary question, the middle model is the balance")
    return pick(BIG, "a long turn, the big model keeps the thread better")


def describe(route_result: Route) -> str:
    """The debug line: which model answered and why, in one sentence."""
    return "Answered by the %s model: %s." % (route_result.label, route_result.reason)
