"""Safe, allowlisted Windows app and known-folder actions.

This module intentionally does not expose arbitrary shell execution.
"""
import os
import subprocess
import sys
from pathlib import Path

APP_COMMANDS = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "task manager": ["taskmgr.exe"],
    "explorer": ["explorer.exe"],
    "settings": ["explorer.exe", "ms-settings:"],
}
FOLDER_NAMES = {
    "desktop": "Desktop",
    "documents": "Documents",
    "downloads": "Downloads",
    "pictures": "Pictures",
    "music": "Music",
    "videos": "Videos",
}


def open_allowed_target(target):
    """Open a fixed app or known user folder. Return a human-readable result."""
    if sys.platform != "win32":
        raise OSError("Windows actions are only available on Windows.")
    key = str(target).strip().lower()
    if key in APP_COMMANDS:
        subprocess.Popen(APP_COMMANDS[key], close_fds=True)
        return f"Opening {key.title()}."
    if key in FOLDER_NAMES:
        path = Path.home() / FOLDER_NAMES[key]
        if not path.is_dir():
            raise FileNotFoundError(f"The {key} folder does not exist: {path}")
        os.startfile(str(path))
        return f"Opening your {key} folder."
    raise ValueError(
        "That action is not in NOVA's safe allowlist. Available: "
        + ", ".join(sorted(APP_COMMANDS.keys() | FOLDER_NAMES.keys()))
    )


def parse_local_command(text):
    """Recognize only explicit, low-risk commands; return None for normal chat."""
    import re
    value = str(text).strip()
    match = re.fullmatch(
        r"(?:please\s+)?(?:open|launch|start)\s+"
        r"(notepad|calculator|calc|paint|task manager|explorer|settings|"
        r"desktop|documents|downloads|pictures|music|videos)(?:\s+please)?[.!]?",
        value,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    target = match.group(1).lower()
    return "calculator" if target == "calc" else target
