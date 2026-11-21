"""Explicit opt-in Windows per-user startup registration."""
from pathlib import Path
import subprocess
import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "NOVA"


def is_startup_enabled():
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(value)
    except FileNotFoundError:
        return False


def set_startup_enabled(enabled):
    """Enable/disable startup for the current Windows user only."""
    if sys.platform != "win32":
        raise OSError("Windows startup registration is available only on Windows")
    import winreg

    if enabled:
        if getattr(sys, "frozen", False):
            command = subprocess.list2cmdline([sys.executable])
        else:
            project_root = Path(__file__).resolve().parents[2]
            command = subprocess.list2cmdline(
                [sys.executable, str(project_root / "main.py")]
            )
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command)
    else:
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, VALUE_NAME)
        except FileNotFoundError:
            pass
