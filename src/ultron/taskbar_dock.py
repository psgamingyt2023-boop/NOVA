"""Put the orb inside the Windows taskbar, and never over an application.

The orb used to be an always-on-top window that slid up over whatever he was doing. He
said so twice: first as "it appears in the taskbar not ontop of it", then plainly as
"its orb is overlaying on apps i need it above taskbar". So the orb now lives inside the
taskbar itself: parented into the taskbar window, sized to the taskbar, positioned to the
left of the clock and the tray icons.

Three rules, in order of importance:

1. Never over an application. The window loses WS_EX_TOPMOST and becomes a child of the
   taskbar, so Windows draws it inside the bar. Every position is clamped to the bar's
   own rectangle, so even a wrong number cannot put it over an app.
2. Never break the taskbar. Nothing here changes the taskbar's own windows - no styles,
   no sizes, no messages, no DestroyWindow. The only window this module ever modifies is
   the orb's.
3. On any doubt, the tray icon. If the taskbar is missing, refuses the window, or the
   parent goes stale, the caller is told to fall back to the plain tray icon rather than
   leaving a floating orb over his apps.

Everything Windows-specific is inside a function and wrapped by the caller, so importing
this on any platform is safe and the pure geometry can be tested anywhere.
"""

from __future__ import annotations

import sys

IS_WIN = sys.platform == "win32"

# Win32 constants, named so the code reads as intent rather than magic numbers.
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CHILD = 0x40000000
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_APPWINDOW = 0x00040000
WS_EX_TOOLWINDOW = 0x00000080
SWP_NOACTIVATE = 0x0010
SWP_NOZORDER = 0x0004
HWND_TOP = 0
GAP = 6


def slot_rect(
    taskbar: tuple[int, int, int, int],
    notify: tuple[int, int, int, int] | None,
    size: int,
    gap: int = GAP,
) -> tuple[int, int, int]:
    """Where a ``size`` by ``size`` orb goes inside the taskbar.

    Returns ``(x, y, size)`` in screen coordinates. The orb sits just left of the
    notification area (clock and tray icons) when that can be found, otherwise at the
    right end of the bar, and it is always clamped inside the bar's rectangle: the
    result can never overlap the clock and can never be drawn outside the taskbar.

    The size is shrunk to fit the bar's height, because an orb taller than the taskbar
    would have to be drawn over the desktop - which is the fault this exists to fix.
    """
    left, top, right, bottom = taskbar
    bar_h = max(0, bottom - top)
    bar_w = max(0, right - left)
    if bar_h <= 0 or bar_w <= 0:
        return (left, top, 0)
    room = max(8, bar_h - 2 * gap)
    size = max(8, min(size, room, max(8, bar_w - 2 * gap)))
    y = top + (bar_h - size) // 2
    # the right-hand limit: the clock's left edge when it is known, else the bar's edge
    limit = right - gap
    if notify:
        n_left, n_top, n_right, n_bottom = notify
        # only trust a notification rect that actually sits inside this taskbar
        if n_right > n_left and n_left >= left and n_right <= right + 1:
            limit = min(limit, n_left - gap)
    x = limit - size
    x = max(left + gap, min(x, right - gap - size))
    return (x, y, size)


def _user32():
    import ctypes

    return ctypes.windll.user32


def taskbar_handle() -> int:
    """The primary taskbar window, or 0. Never creates anything."""
    if not IS_WIN:
        return 0
    try:
        return int(_user32().FindWindowW("Shell_TrayWnd", None) or 0)
    except Exception:  # noqa: BLE001 - a missing taskbar is a normal answer here
        return 0


def notify_handle(taskbar: int) -> int:
    """The clock-and-tray area inside the taskbar, or 0 if it cannot be found."""
    if not IS_WIN or not taskbar:
        return 0
    try:
        return int(_user32().FindWindowExW(taskbar, 0, "TrayNotifyWnd", None) or 0)
    except Exception:  # noqa: BLE001
        return 0


def _rect(hwnd: int) -> tuple[int, int, int, int] | None:
    from ctypes import byref, wintypes

    try:
        r = wintypes.RECT()
        if not _user32().GetWindowRect(hwnd, byref(r)):
            return None
        return (int(r.left), int(r.top), int(r.right), int(r.bottom))
    except Exception:  # noqa: BLE001
        return None


def place(hwnd: int, taskbar: int, notify: int, size: int) -> bool:
    """Move the orb to its slot inside the taskbar. Coordinates are the bar's own."""
    from ctypes import byref, wintypes

    bar = _rect(taskbar)
    if not bar:
        return False
    x, y, size = slot_rect(bar, _rect(notify) if notify else None, size)
    if size <= 0:
        return False
    user32 = _user32()
    # the slot is in screen coordinates; a child window wants its parent's client ones
    pt = wintypes.POINT(x, y)
    try:
        user32.ScreenToClient(taskbar, byref(pt))
    except Exception:  # noqa: BLE001 - fall back to the raw numbers
        pass
    return bool(
        user32.SetWindowPos(
            hwnd, HWND_TOP, int(pt.x), int(pt.y), int(size), int(size),
            SWP_NOACTIVATE | SWP_NOZORDER,
        )
    )


def dock(hwnd: int, size: int) -> tuple[bool, str]:
    """Parent the orb into the taskbar. ``(ok, note)`` - never raises.

    The note is what Check this PC reports, so it says which path was taken and, when it
    failed, the one thing that failed.
    """
    if not IS_WIN:
        return (False, "not Windows: the tray icon")
    if not hwnd:
        return (False, "the orb has no window yet: the tray icon")
    taskbar = taskbar_handle()
    if not taskbar:
        return (False, "no taskbar window: the tray icon")
    try:
        user32 = _user32()
        # a child of the taskbar, drawn as part of the bar, never on top of an app
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        user32.SetWindowLongW(hwnd, GWL_STYLE, (style & ~WS_POPUP) | WS_CHILD)
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ex = (ex & ~WS_EX_TOPMOST & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)
        if not user32.SetParent(hwnd, taskbar):
            return (False, "the taskbar refused the window: the tray icon")
        if int(user32.GetParent(hwnd) or 0) != taskbar:
            return (False, "the taskbar did not keep the window: the tray icon")
        notify = notify_handle(taskbar)
        if not place(hwnd, taskbar, notify, size):
            return (False, "could not position it in the taskbar: the tray icon")
        return (True, "in the taskbar, left of the clock")
    except Exception as exc:  # noqa: BLE001 - any failure means the tray icon
        return (False, f"docking failed ({type(exc).__name__}): the tray icon")


def still_docked(hwnd: int) -> bool:
    """True while the orb is still a child of the live taskbar.

    Explorer restarting destroys the taskbar and leaves the orb parented to nothing, so
    this is asked before every attempt to keep it docked.
    """
    if not IS_WIN or not hwnd:
        return False
    try:
        user32 = _user32()
        taskbar = taskbar_handle()
        if not taskbar or not user32.IsWindow(taskbar):
            return False
        return int(user32.GetParent(hwnd) or 0) == taskbar
    except Exception:  # noqa: BLE001
        return False


def undock(hwnd: int) -> bool:
    """Give the orb back to the desktop as an ordinary window - not a topmost one."""
    if not IS_WIN or not hwnd:
        return False
    try:
        user32 = _user32()
        user32.SetParent(hwnd, None)
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        user32.SetWindowLongW(hwnd, GWL_STYLE, (style & ~WS_CHILD) | WS_POPUP)
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ex = (ex & ~WS_EX_TOPMOST) | WS_EX_TOOLWINDOW
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)
        return int(user32.GetParent(hwnd) or 0) == 0
    except Exception:  # noqa: BLE001
        return False
