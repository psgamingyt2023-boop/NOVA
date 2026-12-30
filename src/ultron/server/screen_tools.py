"""The screen actions, as tools the conversation can call.

The split is who chose the target, not how loud the action sounds:

  - He said it ("take a screenshot", "type this into the box"): the target came out
    of his own sentence, so his sentence is the approval. It runs, and the log
    records the exact target and what was done.
  - NOVA chose it for itself: this module is not the path. That one asks for a
    card, through AutonomyActions.ask_for_pc, every time.
  - Unattended: the action door refuses, whichever of the two it was.

Anything that sends something outward, deletes, spends or closes an app with
unsaved work is not here at all: those keep their card even when he names them.
"""

from __future__ import annotations

from typing import Any

#: The tool names the model may call. Each maps to one action in the door.
NAMES = ("focus_window", "type_text", "press_keys", "click_at", "screenshot")


def run(name: str, args: dict[str, Any], said: str = "") -> str:
    """Run one screen action he asked for. Returns a sentence, as the tools do."""
    from ultron.autonomy.actions import AutonomyActions
    from ultron.autonomy.log import ActionLogError

    if name not in NAMES:
        return f"I don't have a screen action called {name}."
    try:
        outcome = AutonomyActions().pc_action(name, dict(args or {}), attended=True)
    except ActionLogError as exc:
        # A refusal reads as a sentence: he asked, so it says why it did not happen.
        return str(exc)
    return str(outcome.get("detail") or "Done.")
