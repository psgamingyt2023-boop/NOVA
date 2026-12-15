"""Every Windows permission NOVA needs, in one place, with the real page for each.

An app cannot grant itself any of these, so the honest thing is to name each one,
say what it is for and what breaks without it, and open the exact Windows page
where the switch lives. The deep links here are the documented ms-settings URIs
from Microsoft's "Launch the Settings app" reference, not guesses.

Status is probed, not assumed: the microphone is opened, the screen is captured,
a file is written and removed, the startup entry is read. Where Windows offers no
switch at all (control of the keyboard and mouse is gated by UAC and UIPI, not by
a privacy page) the row says so instead of pointing at a page that would not help.
"""
from __future__ import annotations

import os
import socket
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

ON = "on"
OFF = "off"
UNKNOWN = "unknown"
NOT_APPLICABLE = "not_applicable"

STATUS_WORDS = {ON: "on", OFF: "off", UNKNOWN: "could not be checked",
                NOT_APPLICABLE: "not needed on this system"}

# Verified against Microsoft's ms-settings reference (launch-settings-app).
LINK_MICROPHONE = "ms-settings:privacy-microphone"
LINK_SCREEN_CAPTURE = "ms-settings:privacy-graphicscaptureprogrammatic"
LINK_NOTIFICATIONS = "ms-settings:privacy-notifications"
LINK_DOCUMENTS = "ms-settings:privacy-documents"
LINK_STARTUP = "ms-settings:startupapps"
LINK_NETWORK = "ms-settings:network-status"
LINK_MICROPHONE_SPEECH = "ms-settings:privacy-speech"


@dataclass(frozen=True)
class Capability:
    key: str
    title: str
    why: str
    breaks: str
    link: str = ""
    fix_in_app: str = ""


CAPABILITIES: tuple[Capability, ...] = (
    Capability(
        key="microphone",
        title="Microphone",
        why="So you can say \"Hey NOVA\" and talk instead of typing.",
        breaks="The wake word and every spoken command stay dead.",
        link=LINK_MICROPHONE,
    ),
    Capability(
        key="screen",
        title="Screen capture",
        why="So NOVA can look at your screen when you ask it to, or when a "
            "screenshot is the fastest way to explain a problem.",
        breaks="Screenshots, screen reading and the fix-a-screenshot flow fail.",
        link=LINK_SCREEN_CAPTURE,
    ),
    Capability(
        key="input",
        title="Keyboard and mouse control",
        why="So NOVA can click, type and press shortcuts for you when you ask.",
        breaks="It can still read and answer, but it cannot act on the PC.",
        fix_in_app=("Windows has no switch that grants this: NOVA asks each time it acts, "
                    "and a window running as administrator can only be controlled if NOVA "
                    "is elevated too."),
    ),
    Capability(
        key="files",
        title="File access to your folders",
        why="So NOVA can list, search, move and save files in your Documents, "
            "Downloads and Desktop.",
        breaks="File tasks stop with a permission error instead of finishing.",
        link=LINK_DOCUMENTS,
    ),
    Capability(
        key="notifications",
        title="Notifications",
        why="So NOVA can tell you when a long task finishes while you are in "
            "another window.",
        breaks="A finished run is only visible inside NOVA's window.",
        link=LINK_NOTIFICATIONS,
    ),
    Capability(
        key="startup",
        title="Start with Windows",
        why="So \"Hey NOVA\" works without you opening the app first.",
        breaks="You have to start NOVA yourself after every reboot.",
        link=LINK_STARTUP,
        fix_in_app="Turn it on in NOVA's own settings; Windows lists it under Startup apps.",
    ),
    Capability(
        key="network",
        title="Network (only for the optional cloud brain)",
        why="So a cloud model can answer when you add a key. With no key, nothing "
            "leaves this PC and this is not needed.",
        breaks="Only the cloud path fails; the local brain keeps working offline.",
        link=LINK_NETWORK,
    ),
)


# -- probes ----------------------------------------------------------------
def probe_microphone() -> tuple[str, str]:
    if sys.platform != "win32":
        return NOT_APPLICABLE, "Windows-only check"
    try:
        import sounddevice

        with sounddevice.InputStream(samplerate=16000, channels=1, blocksize=512):
            return ON, "the microphone opened"
    except Exception as error:                                 # noqa: BLE001
        text = str(error).casefold()
        if "permission" in text or "access" in text or "denied" in text:
            return OFF, "Windows refused the microphone"
        return UNKNOWN, "the microphone could not be opened (%s)" % type(error).__name__


def probe_screen() -> tuple[str, str]:
    if sys.platform != "win32":
        return NOT_APPLICABLE, "Windows-only check"
    try:
        from PIL import ImageGrab

        image = ImageGrab.grab()
        if image is not None and image.size[0] > 0:
            return ON, "a frame came back from the screen"
    except Exception as error:                                 # noqa: BLE001
        return OFF, "the screen could not be captured (%s)" % type(error).__name__
    return UNKNOWN, "the screen returned no frame"


def probe_input() -> tuple[str, str]:
    if sys.platform != "win32":
        return NOT_APPLICABLE, "Windows-only check"
    try:
        import pyautogui

        pyautogui.position()
        return ON, ("NOVA can send input; a window running as administrator can only "
                    "be controlled if NOVA is elevated too")
    except Exception as error:                                 # noqa: BLE001
        return OFF, "input control is unavailable (%s)" % type(error).__name__


def probe_files() -> tuple[str, str]:
    problems = []
    for name in ("Documents", "Downloads", "Desktop"):
        folder = Path.home() / name
        if not folder.is_dir():
            continue
        try:
            handle, path = tempfile.mkstemp(prefix="nova-perm-", dir=str(folder))
            os.close(handle)
            os.unlink(path)
        except OSError as error:
            problems.append("%s: %s" % (name, error.strerror or "refused"))
    if problems:
        return OFF, "cannot write to " + "; ".join(problems)
    return ON, "NOVA can write to its folders"


def probe_notifications() -> tuple[str, str]:
    if sys.platform != "win32":
        return NOT_APPLICABLE, "Windows-only check"
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion"
                            r"\PushNotifications") as key:
            enabled, _ = winreg.QueryValueEx(key, "ToastEnabled")
        return (ON if int(enabled) else OFF,
                "toasts are enabled" if int(enabled) else "toasts are turned off for this account")
    except FileNotFoundError:
        return ON, "no block is set for this account"
    except Exception:                                          # noqa: BLE001
        return UNKNOWN, "the notification setting could not be read"


def probe_startup() -> tuple[str, str]:
    if sys.platform != "win32":
        return NOT_APPLICABLE, "Windows-only check"
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            value, _ = winreg.QueryValueEx(key, "NOVA")
        return ON, "NOVA starts with Windows: " + str(value)[:120]
    except FileNotFoundError:
        return OFF, "NOVA is not in the Windows startup list"
    except Exception:                                          # noqa: BLE001
        return UNKNOWN, "the startup entry could not be read"


def probe_network() -> tuple[str, str]:
    from app.core.credentials import get_secret

    if not (get_secret("GROQ_API_KEY") or get_secret("GEMINI_API_KEY")):
        return NOT_APPLICABLE, "no cloud key is set, so nothing needs the network"
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=2):
            return ON, "the network is reachable"
    except OSError:
        return OFF, "no connection could be made"


PROBES: dict[str, Callable[[], tuple[str, str]]] = {
    "microphone": probe_microphone,
    "screen": probe_screen,
    "input": probe_input,
    "files": probe_files,
    "notifications": probe_notifications,
    "startup": probe_startup,
    "network": probe_network,
}


@dataclass
class PermissionState:
    capability: Capability
    status: str
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.status in (ON, NOT_APPLICABLE)

    @property
    def line(self) -> str:
        return "%s: %s" % (self.capability.title, STATUS_WORDS.get(self.status, self.status))


def check_all(probes: Optional[dict] = None) -> list:
    """Every capability with its real status. Never raises: unknown is a status."""
    table = PROBES if probes is None else probes
    states = []
    for capability in CAPABILITIES:
        probe = table.get(capability.key)
        if probe is None:
            states.append(PermissionState(capability, UNKNOWN, "no check available"))
            continue
        try:
            status, detail = probe()
        except Exception as error:                             # noqa: BLE001
            status, detail = UNKNOWN, "the check failed (%s)" % type(error).__name__
        states.append(PermissionState(capability, status, detail))
    return states


def summary(states: list) -> str:
    """One paragraph he can read: what is on, what is off, what will not work."""
    on = [state for state in states if state.status == ON]
    off = [state for state in states if state.status == OFF]
    unknown = [state for state in states if state.status == UNKNOWN]
    lines = []
    if on:
        lines.append("On: " + ", ".join(state.capability.title for state in on) + ".")
    if off:
        lines.append("Still off: " + ", ".join(state.capability.title for state in off) + ".")
        for state in off:
            lines.append("  · " + state.capability.breaks)
    if unknown:
        lines.append("Could not be checked: "
                     + ", ".join(state.capability.title for state in unknown) + ".")
    if not off:
        lines.append("Nothing is blocked. Every capability NOVA needs is available.")
    return "\n".join(lines)


def first_missing(states: list) -> Optional[PermissionState]:
    for state in states:
        if state.status == OFF:
            return state
    return None
