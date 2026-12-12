"""What NOVA may legitimately know about the moment it is speaking into.

Only what the desktop already shows on screen: the foreground window's title and
process, whether that window covers the display, whether the user is on a call,
how long the machine has been idle, and how long this session has run. No
keystrokes, no screen contents, no browsing history.

Everything Windows-specific is guarded: on any other platform, or when a probe
fails, the fields come back empty and the proactive engine stays quiet.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

CALL_PATTERNS = re.compile(
    r"(zoom meeting|zoom webinar|microsoft teams.*(meeting|call)|google meet|webex|"
    r"whatsapp call|calling\.\.\.|discord.*(call|voice)|skype.*call|"
    r"in a call|on a call|huddle)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ActivityContext:
    app: str = ""
    title: str = ""
    fullscreen: bool = False
    on_call: bool = False
    idle_seconds: float = 0.0
    session_minutes: float = 0.0
    hour: int = 0
    minute: int = 0

    def describe(self) -> str:
        return (f"{self.app or 'desktop'} · {self.title[:60] or 'no title'} · "
                f"idle {int(self.idle_seconds)}s · session {int(self.session_minutes)}m")


def looks_like_a_call(title: str) -> bool:
    return bool(CALL_PATTERNS.search(str(title or "")))


# -- Windows probes ---------------------------------------------------------
def _user32():
    import ctypes
    return ctypes.windll.user32


def foreground_window() -> tuple[str, str]:
    """(process name, window title) of the focused window, or ("", "")."""
    if sys.platform != "win32":
        return "", ""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = _user32()
        handle = user32.GetForegroundWindow()
        if not handle:
            return "", ""
        length = user32.GetWindowTextLengthW(handle)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, buffer, length + 1)
        title = buffer.value.strip()

        process_id = wintypes.DWORD()
        user32.GetWindowThreadProcessId(handle, ctypes.byref(process_id))
        app = ""
        try:
            import psutil
            app = psutil.Process(process_id.value).name()
            if app.lower().endswith(".exe"):
                app = app[:-4]
        except Exception:                                    # noqa: BLE001
            app = ""
        return app, title
    except Exception:                                        # noqa: BLE001
        return "", ""


def is_fullscreen() -> bool:
    """True when the foreground window covers its whole monitor."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = _user32()
        handle = user32.GetForegroundWindow()
        if not handle:
            return False
        rect = wintypes.RECT()
        if not user32.GetWindowRect(handle, ctypes.byref(rect)):
            return False
        screen_w = user32.GetSystemMetrics(0)
        screen_h = user32.GetSystemMetrics(1)
        return (rect.right - rect.left) >= screen_w and (rect.bottom - rect.top) >= screen_h
    except Exception:                                        # noqa: BLE001
        return False


def idle_seconds() -> float:
    """Seconds since the last keyboard or mouse input."""
    if sys.platform != "win32":
        return 0.0
    try:
        import ctypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        info = LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not _user32().GetLastInputInfo(ctypes.byref(info)):
            return 0.0
        millis = _user32().GetTickCount() - info.dwTime
        return max(0.0, millis / 1000.0)
    except Exception:                                        # noqa: BLE001
        return 0.0


def read_context(session_minutes: float = 0.0,
                 now: Optional[datetime] = None) -> ActivityContext:
    """One snapshot. Empty fields on any platform that cannot answer."""
    stamp = now or datetime.now()
    app, title = foreground_window()
    return ActivityContext(
        app=app,
        title=title,
        fullscreen=is_fullscreen(),
        on_call=looks_like_a_call(title),
        idle_seconds=idle_seconds(),
        session_minutes=float(session_minutes),
        hour=stamp.hour,
        minute=stamp.minute,
    )
