"""The applications NOVA may drive, and how to reach each one.

A profile is a fixed launch command plus the window titles it answers to. Nothing
here builds a command line out of model text: the model picks a profile by key,
and the profile decides the argument list. An unknown key is refused.

Where a real command-line tool is the better instrument, the profile points at it
instead of the window. VS Code is the clearest case: `code --goto file:line` opens
the exact line, so NOVA never types into the editor to reach it.
"""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

from app.external.driver import PlatformUnsupported, launch_process

IS_WINDOWS = sys.platform == "win32"

EDITOR = "editor"
TERMINAL = "terminal"
BROWSER = "browser"
MESSENGER = "messenger"


@dataclass(frozen=True)
class AppProfile:
    key: str
    label: str
    kind: str
    exe_names: tuple[str, ...]
    window_hints: tuple[str, ...]
    candidates: tuple[str, ...] = ()          # absolute paths to try, in order
    cli: tuple[str, ...] = ()                 # a real CLI that is better than keys
    notes: str = ""


PROFILES: dict[str, AppProfile] = {
    "vscode": AppProfile(
        key="vscode",
        label="VS Code",
        kind=EDITOR,
        exe_names=("Code.exe", "code"),
        window_hints=("Visual Studio Code",),
        candidates=(
            r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
            r"%PROGRAMFILES%\Microsoft VS Code\Code.exe",
        ),
        cli=("code",),
        notes="Opened with `code --goto file:line` so the caret lands on the line "
              "that changed. NOVA does not type code into the editor.",
    ),
    "terminal": AppProfile(
        key="terminal",
        label="Windows Terminal",
        kind=TERMINAL,
        exe_names=("WindowsTerminal.exe", "wt.exe", "cmd.exe", "powershell.exe"),
        window_hints=("Windows Terminal", "Command Prompt", "PowerShell"),
        candidates=(r"%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe",),
        cli=("wt", "cmd"),
        notes="Commands run in a visible window so the user sees them, and the "
              "same fixed-argv runner is used.",
    ),
    "chrome": AppProfile(
        key="chrome",
        label="Google Chrome",
        kind=BROWSER,
        exe_names=("chrome.exe",),
        window_hints=("Google Chrome",),
        candidates=(
            r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe",
            r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe",
            r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
        ),
        cli=("chrome",),
        notes="Pages are read from the accessibility tree. NOVA does not inject "
              "scripts into the page.",
    ),
    "whatsapp": AppProfile(
        key="whatsapp",
        label="WhatsApp",
        kind=MESSENGER,
        exe_names=("WhatsApp.exe",),
        window_hints=("WhatsApp",),
        candidates=(r"%LOCALAPPDATA%\WhatsApp\WhatsApp.exe",),
        notes="Desktop app. A message is only sent after the user approves the "
              "exact words; there is no background posting.",
    ),
    "notepad": AppProfile(
        key="notepad",
        label="Notepad",
        kind=EDITOR,
        exe_names=("notepad.exe",),
        window_hints=("Notepad",),
        candidates=(r"%WINDIR%\System32\notepad.exe",),
        notes="Last-resort editor on a machine without VS Code.",
    ),
}

PROFILE_KEYS = tuple(PROFILES)


def profile_for(key: str) -> AppProfile:
    name = str(key or "").strip().casefold()
    if name not in PROFILES:
        raise ValueError(
            f"{key!r} is not an application NOVA may drive. Known: "
            + ", ".join(PROFILE_KEYS))
    return PROFILES[name]


def _expand(template: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(template)))


def resolve_executable(profile: AppProfile) -> Optional[str]:
    """The real path of this app, or None when it is not installed here."""
    for command in profile.cli[:1]:
        found = shutil.which(command)
        if found:
            return found
    for candidate in profile.candidates:
        path = _expand(candidate)
        if path.is_file():
            return str(path)
    for name in profile.exe_names:
        found = shutil.which(name)
        if found:
            return found
    return None


def is_installed(profile: AppProfile) -> bool:
    return resolve_executable(profile) is not None


def launch_argv(profile: AppProfile, extra: Sequence[str] = ()) -> list[str]:
    """The fixed argument list for this app, with only literal extras appended."""
    executable = resolve_executable(profile)
    if not executable:
        raise FileNotFoundError(
            f"{profile.label} is not installed on this machine, or not on PATH.")
    for item in extra:
        if not isinstance(item, str) or "\x00" in item:
            raise ValueError("An argument must be plain text.")
    return [executable, *[str(item) for item in extra]]


def launch(profile: AppProfile, extra: Sequence[str] = (),
           cwd: Optional[str] = None) -> int:
    """Start the app for real. Returns its process id."""
    return launch_process(launch_argv(profile, extra), cwd=cwd)


def open_in_editor(path: str, line: int = 1, column: int = 1,
                   profile: Optional[AppProfile] = None) -> str:
    """Open a file at a line in the editor, using its CLI when it has one."""
    target = str(path)
    editor = profile or PROFILES["vscode"]
    if editor.key == "vscode" and shutil.which("code"):
        launch_process(["code", "--goto", f"{target}:{int(line)}:{int(column)}"])
        return f"Opened {target}:{line} in VS Code."
    if editor.key == "vscode":
        executable = resolve_executable(editor)
        if executable:
            launch_process([executable, "--goto", f"{target}:{int(line)}:{int(column)}"])
            return f"Opened {target}:{line} in VS Code."
    # No CLI: start the editor and let the user open the file, rather than
    # guessing at keystrokes to reach it.
    launch(editor)
    return (f"Started {editor.label}. Its command-line tool is not installed, so "
            f"NOVA did not try to type its way to {target}.")


def running(profile: AppProfile) -> bool:
    """Is one of this app's processes running? Needs psutil, and says so."""
    try:
        import psutil
    except Exception:                                          # noqa: BLE001
        return False
    wanted = {name.casefold() for name in profile.exe_names}
    for process in psutil.process_iter(["name"]):
        try:
            name = str(process.info.get("name") or "").casefold()
        except Exception:                                      # noqa: BLE001
            continue
        if name in wanted:
            return True
    return False


def require_windows() -> None:
    if not IS_WINDOWS:
        raise PlatformUnsupported(
            "Driving VS Code, the terminal, Chrome or WhatsApp needs Windows. "
            "This machine cannot do it, so NOVA will not pretend to."
        )
