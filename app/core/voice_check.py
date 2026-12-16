"""Three fixed moments, run through the real prompt and the real model, on demand.

He asked for NOVA to talk like a person, and the only honest way to answer "does it"
is to put the three moments he keeps hitting in front of the model and show him what
comes back. Nothing here is graded by a model: the reply is shown exactly as it came,
and the only marks are the ones that can be checked by looking, a closing line that
is not there, a phrase he asked never to hear, more than one question in a turn.

The check never touches his chat history. It builds the same prompt a real turn gets,
minus the conversation, and throws the answer away once it is shown.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

# The three moments, in his words rather than a description of them.
MOMENTS = (
    ("status", "A status question", "what's left?"),
    ("greeting", "A greeting", "hey nova"),
    ("signoff", "Going to bed", "good night, i'm off to sleep"),
)

# Phrases he named as the ones he does not want, plus the usual assistant tells.
BANNED = (
    "let me know if you need anything else",
    "have a great day",
    "i'd be happy to",
    "i hope this helps",
    "great question",
    "let's dive in",
    "certainly!",
    "absolutely!",
)

# A sign-off has to actually sign off. Any of these counts as a closing line.
CLOSINGS = ("sleep", "night", "rest well", "good night", "bye", "take care")


@dataclass
class VoiceCheckResult:
    key: str
    label: str
    line: str
    reply: str = ""
    error: str = ""
    flags: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.error and not self.flags


def check_reply(key: str, reply: str) -> list:
    """What can be seen by looking, with the reason in words he can act on."""
    text = " ".join(str(reply or "").split())
    if not text:
        return ["came back empty"]
    flags = []
    lowered = text.casefold()
    for phrase in BANNED:
        if phrase in lowered:
            flags.append('uses "' + phrase + '"')
    if text.count("?") > 1:
        flags.append("asks more than one question")
    if key == "signoff" and not any(word in lowered for word in CLOSINGS):
        flags.append("no closing line, he asked for one")
    if key == "greeting" and len(text) > 240:
        flags.append("too long for a greeting")
    if key == "status" and len(text) > 400:
        flags.append("too long for a status line")
    return flags


def run(prompt_builder: Callable[[str], str], ask: Callable[[str], str]) -> list:
    """Ask the model all three moments, in order, and keep every answer."""
    results = []
    for key, label, line in MOMENTS:
        result = VoiceCheckResult(key=key, label=label, line=line)
        try:
            prompt = prompt_builder(line)
        except Exception as error:                             # noqa: BLE001
            result.error = "The prompt could not be built (%s)." % type(error).__name__
            results.append(result)
            continue
        try:
            reply = ask(prompt)
        except Exception as error:                             # noqa: BLE001
            result.error = _explain(error)
            results.append(result)
            continue
        result.reply = " ".join(str(reply or "").split())
        result.flags = check_reply(key, result.reply)
        results.append(result)
    return results


def _explain(error: Exception) -> str:
    text = str(error or "").strip() or type(error).__name__
    if "key" in text.casefold() or "provider" in text.casefold():
        return ("No model answered: " + text + ". Add a key or install the offline "
                "brain, then try again.")
    return "The model did not answer: " + text


def summary(results) -> str:
    """One line for the report and the dialog footer."""
    if not results:
        return "Nothing was asked yet."
    failed = [row for row in results if row.error]
    if failed:
        return "%d of %d moments could not be asked." % (len(failed), len(results))
    flagged = [row for row in results if row.flags]
    if not flagged:
        return "All three came back clean."
    return "%d of %d moments need a look: %s." % (
        len(flagged), len(results), ", ".join(row.label.casefold() for row in flagged))
