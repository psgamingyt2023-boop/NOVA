# NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
"""Whether the text NOVA typed actually landed, and what to say about it.

Kept free of Windows imports so the judgement can be tested anywhere: the desktop
control module reads the field and hands the value here.
"""

from __future__ import annotations

PROBE_CHARS = 20


def landed_probe(text: str) -> str:
    """The part of what was typed to look for in the field ("" if nothing was)."""
    first = next((line.strip() for line in (text or "").splitlines() if line.strip()), "")
    return first[:PROBE_CHARS]


def did_land(probe: str, value: str | None) -> bool | None:
    """True: the field shows it. False: the field is empty. None: cannot tell."""
    if not probe:
        return None
    if value is None:
        return None
    if not value:
        return False
    return probe in value


def typed_message(where: str, landed: bool | None) -> str:
    """What to say after typing. Only a clear miss changes the answer."""
    if landed is False:
        return (
            f"I typed into {where} but the field doesn't show the text. It may have gone "
            "somewhere else - check before sending, or ask me to look again."
        )
    return f"Typed into {where}."


def stale_target(name: str, under: str | None) -> str | None:
    """Whether the thing under a saved point is no longer what was asked for.

    NOVA: a click can carry a point chosen when the model last looked. If the page
    moved in between, that point is now something else, and clicking it does the
    wrong thing. *under* is what is at the point now; None means it could not be read,
    which is not evidence of a change.
    """
    wanted = (name or "").strip().lower()
    if not wanted or under is None:
        return None
    found = under.strip().lower()
    if not found or found == wanted:
        return None
    return (
        f"“{name}” is no longer where I saw it - “{under}” is there now. "
        "Ask me to look again rather than clicking the wrong thing."
    )


def scroll_message(direction: str, where: str, moved: bool | None) -> str:
    """What to say after scrolling. NOVA: it used to claim the scroll happened.

    *moved* is True when the window's contents changed, False when they did not, and
    None when the window could not be read (or the check was skipped).
    """
    if moved is False:
        return (
            f"Scrolled {direction} in {where}, but nothing moved - it may already be at "
            "the end, or there is nothing to scroll there."
        )
    return f"Scrolled {direction} in {where}."
