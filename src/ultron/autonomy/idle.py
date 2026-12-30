"""Is he away, and may NOVA work right now?

AUTONOMY_FLOOR.md §1 and §2, plus the answers he was given as defaults: work
happens only while he is away, and scheduled work counts as unattended but may
only read and summarise.

The important property here is that "I cannot tell" is never "yes". An idle
source that fails, a heartbeat that is missing, an unknown platform: all of them
mean NOVA does not work. Being wrong in that direction costs a delayed summary.
Being wrong the other way means it acts while he is sitting there.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time
from pathlib import Path
from typing import Callable

from ultron.autonomy.settings import AutonomySettings

#: Five minutes without touching the machine counts as away.
AWAY_AFTER_SECONDS = 300

#: A heartbeat older than this means the app is not there to tell us anything.
HEARTBEAT_STALE_SECONDS = 120


def _windows_idle_seconds() -> float | None:
    """Seconds since the last keyboard or mouse input, from Windows itself."""

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    try:
        info = LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(info)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):  # type: ignore[attr-defined]
            return None
        ticks = ctypes.windll.kernel32.GetTickCount()  # type: ignore[attr-defined]
        # Both are 32-bit and wrap after 49 days; the mask keeps the subtraction honest.
        elapsed_ms = (ticks - info.dwTime) & 0xFFFFFFFF
        return elapsed_ms / 1000.0
    except Exception:  # noqa: BLE001 - an unreadable idle state is "unknown", not "away"
        return None


class IdleState:
    """How long since he last touched the machine, with an honest 'unknown'."""

    def __init__(self, base_dir: str | os.PathLike[str] | None = None, source: Callable[[], float | None] | None = None) -> None:
        self.base = Path(base_dir) if base_dir is not None else None
        self._source = source

    def heartbeat_path(self) -> Path | None:
        return (self.base / "heartbeat") if self.base is not None else None

    def touch(self) -> None:
        """The app calls this when he types or moves the mouse."""
        path = self.heartbeat_path()
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(str(time.time()), encoding="utf-8")
        except OSError:
            pass

    def seconds_idle(self) -> float | None:
        if self._source is not None:
            return self._source()
        if sys.platform == "win32":
            value = _windows_idle_seconds()
            if value is not None:
                return value
        # Elsewhere: the app's own heartbeat, if it is there and recent enough to
        # mean anything. No heartbeat file at all is unknown, not away.
        path = self.heartbeat_path()
        if path is None or not path.exists():
            return None
        try:
            last = float(path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None
        gap = time.time() - last
        if gap > HEARTBEAT_STALE_SECONDS + AWAY_AFTER_SECONDS:
            return gap  # nobody has touched it for long enough that the file being
            # stale is itself the evidence he is not there
        return max(0.0, gap) if gap <= HEARTBEAT_STALE_SECONDS else None

    def is_away(self, threshold: float = AWAY_AFTER_SECONDS) -> bool:
        seconds = self.seconds_idle()
        if seconds is None:
            return False  # cannot tell means "do not act"
        return seconds >= threshold

    def describe(self, threshold: float = AWAY_AFTER_SECONDS) -> str:
        seconds = self.seconds_idle()
        if seconds is None:
            return "NOVA cannot tell whether you are here, so it will not work"
        if seconds >= threshold:
            return f"you have been away for {int(seconds // 60)} minutes"
        return f"you were active {int(seconds)} seconds ago"


class RunWindow:
    """The one question a scheduler asks before it starts anything."""

    def __init__(self, settings: AutonomySettings, idle: IdleState | None = None) -> None:
        self.settings = settings
        self.idle = idle or IdleState(settings.base)

    def may_run(self, *, scheduled: bool = False, kind: str = "read") -> tuple[bool, str]:
        """(allowed, why). Every reason is written for him to read."""
        if not self.settings.enabled:
            return False, "the autonomy switch is off"
        # A scheduled job counts as unattended: it does not need him to ask again,
        # and it may only read and summarise, never act. It is still work while he
        # is away - a summary that starts rewriting files while he is typing is the
        # thing the quiet rule exists to prevent.
        if scheduled and kind != "read":
            return False, "scheduled work may read and summarise, never act"
        if self.settings.load().get("quiet_only", True):
            if not self.idle.is_away():
                return False, f"not while you are using the PC ({self.idle.describe()})"
            return True, ("a scheduled job he asked for, read only" if scheduled else "you are away")
        if scheduled:
            return True, "a scheduled job he asked for, read only"
        return True, "the switch is on"
