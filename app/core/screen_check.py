"""Look before, act, look again: a step that changes the screen must change it.

What this can prove, and what it cannot:

  - it can prove that something on the screen changed, or that the window list
    changed after an app or a site was opened;
  - it cannot prove the change is the one he wanted. So the honest message is
    "the screen did not change", not "it worked".

A step that leaves the screen identical is treated as a failure, not a success,
because that is what the silent half-done action looks like from the outside.
"""
from __future__ import annotations

import hashlib
from typing import Optional

# Tools that are supposed to have a visible effect.
VISUAL_TOOLS = {"click_screen", "type_text", "send_hotkey", "open_app", "open_website",
                "focus_window"}

GRID = 48          # the screen is reduced to a 48x48 grey grid before comparing


def fingerprint(image=None) -> str:
    """A cheap, stable fingerprint of one screen frame."""
    if image is None:
        return ""
    try:
        small = image.scaled(GRID, GRID)
        width, height = small.width(), small.height()
        digest = hashlib.sha256()
        for y in range(height):
            for x in range(width):
                pixel = small.pixelColor(x, y)
                grey = (pixel.red() + pixel.green() + pixel.blue()) // 3
                digest.update(bytes((grey,)))
        return digest.hexdigest()[:32]
    except Exception:                                          # noqa: BLE001
        return ""


def capture():
    """One frame of the screen, or None when it cannot be read."""
    try:
        from PIL import ImageGrab

        return ImageGrab.grab()
    except Exception:                                          # noqa: BLE001
        return None


def window_titles() -> list:
    """The visible window titles, or an empty list when that cannot be read."""
    try:
        from app.brain import desktop_tools

        return list(desktop_tools._list_windows())
    except Exception:                                          # noqa: BLE001
        return []


def before_and_after(tool: str, run, capture_fn=None, windows_fn=None):
    """Run one visual step and say whether anything changed.

    Returns (result, changed, detail). `changed` is True when the screen or the
    window list differs, and None when there was no way to look.
    """
    capture_fn = capture_fn or capture
    windows_fn = windows_fn or window_titles
    before_frame = fingerprint(capture_fn())
    before_windows = windows_fn() if tool in ("open_app", "open_website", "focus_window") else None
    result = run()
    after_frame = fingerprint(capture_fn())
    after_windows = windows_fn() if before_windows is not None else None
    if before_windows is not None and before_windows != after_windows:
        return result, True, "the window list changed"
    if before_frame and after_frame:
        if before_frame != after_frame:
            return result, True, "the screen changed"
        return result, False, "the screen did not change"
    return result, None, "the screen could not be compared"
