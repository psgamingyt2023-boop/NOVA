"""Explicitly invoked Windows desktop automation primitives.

All actions are initiated by the user through the UI. This module does not
execute model-generated shell commands or run background input hooks.
"""
import re
import sys
import webbrowser
from urllib.parse import urlparse


SAFE_HOTKEYS = {
    "ctrl+a": ("ctrl", "a"),
    "ctrl+c": ("ctrl", "c"),
    "ctrl+v": ("ctrl", "v"),
    "ctrl+x": ("ctrl", "x"),
    "ctrl+z": ("ctrl", "z"),
    "ctrl+y": ("ctrl", "y"),
    "ctrl+s": ("ctrl", "s"),
    "ctrl+f": ("ctrl", "f"),
    "ctrl+t": ("ctrl", "t"),
    "ctrl+w": ("ctrl", "w"),
    "ctrl+n": ("ctrl", "n"),
    "ctrl+l": ("ctrl", "l"),
    "ctrl+shift+esc": ("ctrl", "shift", "esc"),
    "alt+tab": ("alt", "tab"),
    "shift+tab": ("shift", "tab"),
    "win+e": ("win", "e"),
    "win+d": ("win", "d"),
    "enter": ("enter",),
    "esc": ("esc",),
    "tab": ("tab",),
    "space": ("space",),
}
MAX_TYPED_CHARS = 4000


def _pyautogui():
    if sys.platform != "win32":
        raise OSError("Desktop input automation is supported on Windows only.")
    try:
        import pyautogui
    except ImportError as error:
        raise RuntimeError(
            "Desktop automation components are not installed. Update NOVA or install requirements-automation.txt."
        ) from error
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.12
    return pyautogui


def normalize_website_address(address):
    """Validate and normalize a user-supplied HTTP(S) address without opening it."""
    raw = str(address).strip()
    if not raw:
        raise ValueError("Enter a website address.")
    if any(character.isspace() for character in raw):
        raise ValueError("Website addresses cannot contain spaces or whitespace.")
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", raw) and not raw.lower().startswith(("http://", "https://")):
        raise ValueError("Only normal http:// and https:// website addresses are supported.")
    if not raw.lower().startswith(("http://", "https://")):
        raw = "https://" + raw
    parsed = urlparse(raw)
    try:
        parsed.port
    except ValueError as error:
        raise ValueError("The website address contains an invalid port.") from error
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only normal http:// and https:// website addresses are supported.")
    if parsed.username or parsed.password:
        raise ValueError("Website addresses containing embedded credentials are not allowed.")
    if any(character in parsed.hostname for character in " /\\\\"):
        raise ValueError("The website address contains an invalid host name.")
    return raw


def open_website(address):
    """Open only a normal HTTP(S) website in the default browser."""
    raw = normalize_website_address(address)
    parsed = urlparse(raw)
    webbrowser.open(raw, new=2)
    return f"Opening {parsed.hostname} in your default browser."


def parse_automation_command(text):
    """Parse a tiny set of explicit, low-risk desktop commands.

    This is intentionally deterministic: it does not turn arbitrary chat into
    mouse/keyboard actions or execute model-generated command strings.
    """
    value = str(text).strip()
    match = re.fullmatch(
        r"(?:please\s+)?open\s+(?:the\s+)?(?:website|site|url)\s+(.+?)[.!]?",
        value,
        flags=re.IGNORECASE,
    )
    if match:
        address = match.group(1).strip().strip("'\"")
        if address:
            return ("open_website", {"address": address})
    if re.fullmatch(
        r"(?:please\s+)?(?:show|list)(?:\s+me)?\s+(?:the\s+)?(?:open\s+)?windows[.!]?",
        value,
        flags=re.IGNORECASE,
    ):
        return ("list_windows", {})
    match = re.fullmatch(r"(?:please\s+)?focus\s+window\s+(.+)", value, flags=re.IGNORECASE)
    if match:
        title = match.group(1).strip().strip("'\"")
        if title and len(title) <= 180:
            return ("focus_window", {"title": title})
    return None


def type_into_active_window(text):
    """Type a bounded, printable ASCII string into the currently focused window."""
    value = str(text)
    if not value.strip():
        raise ValueError("There is no text to type.")
    if len(value) > 1000:
        raise ValueError("Agent text entry is limited to 1,000 characters per action.")
    if any(ord(character) < 32 or ord(character) > 126 for character in value):
        raise ValueError("Agent text entry currently supports printable ASCII characters only.")
    automation = _pyautogui()
    automation.write(value, interval=0.005)
    return f"Typed {len(value)} characters into the active window."


def send_hotkey(name):
    """Send a deliberately small keyboard shortcut allowlist."""
    key = re.sub(r"\s+", "", str(name).lower())
    if key not in SAFE_HOTKEYS:
        raise ValueError("That shortcut is not in NOVA's approved shortcut list.")
    _pyautogui().hotkey(*SAFE_HOTKEYS[key])
    return f"Sent keyboard shortcut {key}."


def click_screen(x, y, double=False):
    """Click a screen coordinate after the UI has obtained user confirmation."""
    automation = _pyautogui()
    x, y = int(x), int(y)
    width, height = automation.size()
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError(f"Coordinates must be inside the {width} × {height} screen.")
    automation.click(x=x, y=y, clicks=2 if double else 1, interval=0.12)
    return f"{'Double-clicked' if double else 'Clicked'} screen position {x}, {y}."


def capture_screen():
    """Capture the current desktop only when explicitly requested by the user."""
    return _pyautogui().screenshot()


def list_visible_windows():
    """Return visible top-level windows using Windows UI Automation."""
    if sys.platform != "win32":
        raise OSError("Window inspection is supported on Windows only.")
    try:
        from pywinauto import Desktop
    except ImportError as error:
        raise RuntimeError("Install NOVA's Windows automation components first.") from error
    result = []
    for window in Desktop(backend="uia").windows():
        try:
            title = window.window_text().strip()
            if title and window.is_visible():
                result.append(title[:180])
        except Exception:
            continue
    return sorted(set(result), key=str.casefold)


def activate_window(title):
    """Activate a visible window by its exact title, not a fuzzy AI-generated match."""
    wanted = str(title).strip()
    if not wanted or len(wanted) > 180:
        raise ValueError("Enter an exact visible window title.")
    try:
        from pywinauto import Desktop
    except ImportError as error:
        raise RuntimeError("Install NOVA's Windows automation components first.") from error
    matches = []
    for window in Desktop(backend="uia").windows():
        try:
            if window.is_visible() and window.window_text().strip() == wanted:
                matches.append(window)
        except Exception:
            continue
    if len(matches) != 1:
        raise LookupError("NOVA could not find exactly one visible window with that title.")
    matches[0].set_focus()
    return f"Focused window: {wanted}."
