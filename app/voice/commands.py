"""Bridge recognized voice commands to safe local NOVA actions.

Two things happen here before a recognised phrase becomes a command:

  * Hinglish word order is turned into the English one the rest of NOVA understands.
    He speaks Hinglish by default, and "google chrome kholo" recognised perfectly is
    still not a command any other part of the app reads. "open google chrome" is.
  * Nothing is invented: a phrase that matches none of these patterns is returned
    unchanged, so ordinary speech reaches the model exactly as it was heard.
"""
from __future__ import annotations

import re

from app.platform.windows_actions import parse_local_command, open_allowed_target

# (what he said, at the end of the phrase) -> (the English verb, whether a "for" fits)
_TRAILING_VERBS = (
    (r"(?:khol\s*do|kholo|khol\s*dena|kholna)", "open", False),
    (r"(?:band\s*kar\s*do|band\s*karo|band\s*kar|band)", "close", False),
    (r"(?:dikha\s*do|dikhao|dikha)", "show", False),
    (r"(?:khojo|dhundo|dhoondo|search\s*karo)", "search for", False),
    (r"(?:chala\s*do|chalao|bajao)", "play", False),
    (r"(?:bhej\s*do|bhejo)", "send", False),
    (r"(?:banao|bana\s*do)", "create", False),
)

_TRAILING = re.compile(
    r"^(?P<target>.+?)\s+(?:" + "|".join(pattern for pattern, _verb, _for in _TRAILING_VERBS)
    + r")$", re.IGNORECASE)


def _verb_for(tail: str):
    tail = " ".join(str(tail).lower().split())
    for pattern, verb, needs_for in _TRAILING_VERBS:
        if re.fullmatch(pattern, tail):
            return verb, needs_for
    return None, False


def normalize_command(text):
    """Turn a Hinglish command into the English one, and leave everything else alone.

    "google chrome kholo" becomes "open google chrome"; "notepad band karo" becomes
    "close notepad"; a sentence with no such verb comes back exactly as it arrived.
    """
    phrase = " ".join(str(text or "").split())
    if not phrase:
        return phrase
    match = _TRAILING.match(phrase)
    if not match:
        return phrase
    tail = phrase[match.end("target"):].strip()
    verb, needs_for = _verb_for(tail)
    if not verb:
        return phrase
    target = match.group("target").strip(" ,.")
    if not target:
        return phrase
    return "%s %s%s" % (verb, "for " if needs_for else "", target)


def handle_voice_command(text):
    target = parse_local_command(text)
    if target is None:
        return None
    return open_allowed_target(target)
