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
