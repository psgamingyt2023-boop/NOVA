"""Every app he actually has, by the name he would say.

The local command path only knew seven apps by name. Everything else - "open chrome",
"open whatsapp", "open spotify" - fell through to the model, and with no key set up that
meant nothing happened at all. This reads the Start Menu shortcuts Windows already has,
which is the same list the Start menu itself offers, so "open X" works for the apps he
installed and works instantly and offline.

Nothing here runs a shell or invents a path: a match is a shortcut that exists on disk,
and a name that matches nothing returns None so the request goes on to the rest of NOVA.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

# Names people say that are not the shortcut's name.
SPOKEN_ALIASES = {
    "chrome": "google chrome",
    "google": "google chrome",
    "browser": "google chrome",
    "edge": "microsoft edge",
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "code": "visual studio code",
    "word": "microsoft word",
    "excel": "microsoft excel",
    "powerpoint": "microsoft powerpoint",
    "whatsapp": "whatsapp",
    "telegram": "telegram desktop",
    "spotify": "spotify",
    "steam": "steam",
    "discord": "discord",
    "vlc": "vlc media player",
    "file explorer": "file explorer",
    "files": "file explorer",
}

# Folders Windows keeps shortcuts in, per user and for everyone.
_START_MENU_PARTS = (
    ("APPDATA", r"Microsoft\Windows\Start Menu\Programs"),
    ("PROGRAMDATA", r"Microsoft\Windows\Start Menu\Programs"),
)

_SKIP_WORDS = ("uninstall", "readme", "help", "website", "documentation", "release notes",
               "check for updates", "license")


def _shortcut_roots():
    roots = []
    for variable, tail in _START_MENU_PARTS:
        base = os.getenv(variable, "")
        if base:
            path = Path(base) / tail
            if path.is_dir():
                roots.append(path)
    return roots


def _clean(name):
    text = re.sub(r"[^a-z0-9 ]", " ", str(name or "").lower())
    return " ".join(text.split())


# Walking the Start Menu costs a few tens of milliseconds; he says "open" often, so
# the walk is kept for a minute rather than repeated on every command.
_CACHE = {"at": 0.0, "index": {}}
_CACHE_SECONDS = 60.0


def cached_index(now=None):
    import time

    now = time.time() if now is None else float(now)
    if not _CACHE["index"] or now - _CACHE["at"] > _CACHE_SECONDS:
        _CACHE["index"] = build_index()
        _CACHE["at"] = now
    return _CACHE["index"]


def forget_index():
    """Drop the cached list, for a test or after an install."""
    _CACHE["index"] = {}
    _CACHE["at"] = 0.0


def build_index(roots=None):
    """{spoken name: shortcut path} from the Start Menu, most specific name wins."""
    roots = _shortcut_roots() if roots is None else list(roots)
    index = {}
    for root in roots:
        try:
            shortcuts = list(Path(root).rglob("*.lnk"))
        except OSError:
            continue
        for shortcut in shortcuts:
            name = _clean(shortcut.stem)
            if not name or any(word in name for word in _SKIP_WORDS):
                continue
            index.setdefault(name, str(shortcut))
    return index


def resolve_app(spoken, index=None):
    """The shortcut for what he said, or None when nothing sensible matches.

    Exact name first, then a spoken alias, then a name that starts with what he said.
    A substring match is deliberately not used: "open word" must not open WordPad, and
    opening the wrong program is worse than asking again.
    """
    index = cached_index() if index is None else index
    wanted = _clean(spoken)
    if not wanted:
        return None
    if wanted in index:
        return index[wanted]
    alias = SPOKEN_ALIASES.get(wanted)
    if alias and alias in index:
        return index[alias]
    # "chrome" for "Google Chrome": compare against the last word of each name too,
    # which is how most people shorten an app's name.
    for name, path in index.items():
        if name.split()[-1] == wanted:
            return path
    for name, path in index.items():
        # Only a whole word of the shortcut's name: "word" must never open WordPad,
        # because opening the wrong program is worse than asking him again.
        if name.startswith(wanted + " "):
            return path
    return None
