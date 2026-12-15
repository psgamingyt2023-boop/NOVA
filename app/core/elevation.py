"""Elevation, handled up front and per step, never silently.

What is honest here:

  - NOVA is a desktop app, and most of what it does needs no administrator rights.
    Running everything elevated would give a model mistake full power over the
    machine, so the default recommendation is to run normally.
  - Windows will not let an app raise itself. Requesting elevation is one UAC
    prompt the user sees and can refuse; there is no silent version, and NOVA
    never claims otherwise.
  - The choice at startup is remembered and asked once. A step that genuinely
    needs administrator rights asks for that step alone, names it and what it
    will do, and nothing elevated is kept afterwards.
  - If the user refuses, the step fails with the privilege named. A step never
    half-succeeds quietly.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Optional

NORMAL = "normal"
ELEVATED = "elevated"

# Tools whose work can need administrator rights. Empty today: every tool NOVA
# ships runs as the user. The mapping exists so a tool that needs it cannot be
# added without this path being exercised.
ADMIN_TOOLS: dict[str, str] = {}

DEFAULT_REASON = (
    "Run NOVA normally. Everything it does today works as your user, and if it ran "
    "elevated, a model mistake would have full power over this PC."
)
ELEVATED_REASON = (
    "Restart elevated. Only do this if a task keeps hitting a permission wall: every "
    "action NOVA takes, including a model mistake, would then run as administrator."
)
DECLINED_MESSAGE = (
    "Administrator rights were not granted for this step, so it did not run. The rest "
    "of the run has not continued. You can run this step yourself, or allow elevation "
    "when NOVA asks for it."
)


def state_path() -> Path:
    base = os.getenv("NOVA_STATE_DIR", "").strip()
    root = Path(base) if base else Path.home() / ".nova"
    return root / "elevation.json"


def is_elevated() -> bool:
    """True when this process already has administrator rights."""
    if sys.platform == "win32":
        try:
            import ctypes

            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:                                      # noqa: BLE001
            return False
    try:
        return os.geteuid() == 0
    except AttributeError:
        return False


def _load() -> dict:
    try:
        return json.loads(state_path().read_text(encoding="utf-8")) or {}
    except Exception:                                          # noqa: BLE001
        return {}


def _save(data: dict) -> None:
    try:
        path = state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


def startup_choice() -> str:
    """What he chose at startup: normal, elevated, or empty for never asked."""
    choice = str(_load().get("choice", "")).strip()
    return choice if choice in (NORMAL, ELEVATED) else ""


def set_startup_choice(choice: str) -> None:
    if choice not in (NORMAL, ELEVATED):
        return
    data = _load()
    data["choice"] = choice
    _save(data)


def should_offer(already_elevated: Optional[bool] = None) -> bool:
    """Ask once, and never again, and only when NOVA is not already elevated."""
    elevated = is_elevated() if already_elevated is None else already_elevated
    return not elevated and not startup_choice()


def offer_text() -> str:
    return ("NOVA can run normally or as administrator. Windows will show one prompt if "
            "you choose administrator; NOVA cannot raise itself silently.\n\n"
            + DEFAULT_REASON)


def recommended_choice() -> str:
    return NORMAL


def relaunch_elevated(argv: Optional[list] = None) -> bool:
    """Ask Windows to restart NOVA elevated. False when he refused the prompt."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        parameters = " ".join('"%s"' % item for item in (argv or sys.argv[1:]))
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, parameters or None, None, 1)
        # ShellExecuteW returns > 32 on success; 5 means the prompt was refused.
        return int(result) > 32
    except Exception:                                          # noqa: BLE001
        return False


def needs_admin(tool_name: str) -> bool:
    return str(tool_name) in ADMIN_TOOLS


def admin_reason(tool_name: str) -> str:
    return ADMIN_TOOLS.get(str(tool_name), "")


class ElevationDeclined(Exception):
    """The user said no to the prompt, or Windows refused to raise the step."""


def request_step_elevation(step_description: str, confirm=None) -> bool:
    """Ask for one step only. Raises ElevationDeclined when the answer is no."""
    if confirm is not None and not confirm(step_description):
        raise ElevationDeclined(DECLINED_MESSAGE)
    if not relaunch_elevated([]):
        raise ElevationDeclined(DECLINED_MESSAGE)
    return True


def indicator_text(already_elevated: Optional[bool] = None) -> str:
    """What the window shows so he always knows the privilege level."""
    elevated = is_elevated() if already_elevated is None else already_elevated
    return "ELEVATED · actions run as administrator" if elevated else ""
