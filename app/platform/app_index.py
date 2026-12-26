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


# -- apps that are not in the Start Menu at all ------------------------------
# Chrome is the one he named, and it is the usual case: on many Windows machines it
# installs no Start Menu shortcut, only a desktop icon and a registry entry. So a
# name that is not in the Start Menu is looked for in the two places Windows itself
# keeps: the App Paths registry key, which every launchable app registers, and the
# folders programs install into.
APP_PATHS_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"

# The executable a spoken name means, when it is not simply the name plus .exe.
EXE_NAMES = {
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "firefox": "firefox.exe",
    "brave": "brave.exe",
    "opera": "launcher.exe",
    "code": "Code.exe",
    "vs code": "Code.exe",
    "visual studio code": "Code.exe",
    "spotify": "Spotify.exe",
    "telegram": "Telegram.exe",
    "whatsapp": "WhatsApp.exe",
    "discord": "Discord.exe",
    "steam": "steam.exe",
    "vlc": "vlc.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "paint": "mspaint.exe",
    "word": "WINWORD.EXE",
    "excel": "EXCEL.EXE",
    "powerpoint": "POWERPNT.EXE",
    "outlook": "OUTLOOK.EXE",
    "zoom": "Zoom.exe",
    "obs": "obs64.exe",
}

# Where the installers put them, relative to a standard Windows folder.
WELL_KNOWN = {
    "chrome.exe": (r"Google\Chrome\Application\chrome.exe",),
    "msedge.exe": (r"Microsoft\Edge\Application\msedge.exe",),
    "firefox.exe": (r"Mozilla Firefox\firefox.exe",),
    "brave.exe": (r"BraveSoftware\Brave-Browser\Application\brave.exe",),
    "Code.exe": (r"Microsoft VS Code\Code.exe",),
    "Spotify.exe": (r"Spotify\Spotify.exe",),
    "Telegram.exe": (r"Telegram Desktop\Telegram.exe",),
    "WhatsApp.exe": (r"WhatsApp\WhatsApp.exe",),
    "Discord.exe": (r"Discord\Discord.exe",),
    "steam.exe": (r"Steam\steam.exe",),
    "vlc.exe": (r"VideoLAN\VLC\vlc.exe",),
}


def _registry_lookup(exe, registry=None):
    """The path Windows keeps for a launchable program, or "" when it has none."""
    if registry is not None:
        return str(registry.get(exe.casefold(), "") or "")
    try:
        import winreg
    except Exception:                                          # noqa: BLE001
        return ""
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (0, getattr(winreg, "KEY_WOW64_64KEY", 0),
                     getattr(winreg, "KEY_WOW64_32KEY", 0)):
            try:
                with winreg.OpenKey(root, APP_PATHS_KEY + "\\" + exe, 0,
                                    winreg.KEY_READ | view) as key:
                    value, _kind = winreg.QueryValueEx(key, "")
                    if value:
                        return str(value)
            except OSError:
                continue
    return ""


def _well_known(exe, environ=None, exists=None):
    environ = os.environ if environ is None else environ
    exists = (lambda path: Path(path).is_file()) if exists is None else exists
    bases = [environ.get("LOCALAPPDATA", ""), environ.get("PROGRAMFILES", ""),
             environ.get("PROGRAMFILES(X86)", ""), environ.get("PROGRAMW6432", "")]
    for relative in WELL_KNOWN.get(exe, ()):
        for base in bases:
            if not base:
                continue
            # Split on the separator Windows writes, so the join is right on any
            # machine and the path is a real one on Windows.
            candidate = str(Path(base, *relative.split("\\")))
            if exists(candidate):
                return candidate
    return ""


def executable_for(spoken, *, registry=None, environ=None, exists=None,
                   which=None):
    """The full path of the program a spoken name means, or "" when unknown.

    Start Menu first, because that is the name he sees. Then App Paths, which is how
    Windows itself resolves "chrome" from the Run box. Then the folders installers
    use. A miss is still a miss: no path is invented.
    """
    import shutil

    wanted = _clean(spoken)
    if not wanted:
        return ""
    which = shutil.which if which is None else which
    names = []
    exe = EXE_NAMES.get(wanted)
    if exe:
        names.append(exe)
    alias = SPOKEN_ALIASES.get(wanted, "")
    if alias and EXE_NAMES.get(alias):
        names.append(EXE_NAMES[alias])
    names.append(wanted.replace(" ", "") + ".exe")
    names.append(wanted + ".exe")
    seen = []
    for name in names:
        if name.casefold() in seen:
            continue
        seen.append(name.casefold())
        found = _registry_lookup(name, registry)
        if found:
            return found
        found = _well_known(name, environ, exists)
        if found:
            return found
        found = which(name) or ""
        if found:
            return found
    return ""


def resolve_app_or_program(spoken, index=None):
    """The thing to launch for a spoken name: a shortcut, or a program's path."""
    path = resolve_app(spoken) if index is None else resolve_app(spoken, index)
    if path:
        return path
    return executable_for(spoken) or None
