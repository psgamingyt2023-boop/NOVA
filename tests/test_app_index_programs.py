"""Apps that are not in the Start Menu still have to open.

He said "it still cant open chrome". Chrome is the usual case: on many Windows
machines it installs no Start Menu shortcut at all, so a resolver that only reads
shortcuts finds nothing and the request goes nowhere. These tests pin the three
places Windows itself looks, and pin that a miss stays a miss.
"""
from pathlib import Path

from app.platform import app_index


def test_chrome_is_found_through_app_paths_when_no_shortcut_exists():
    registry = {"chrome.exe": r"C:\Program Files\Google\Chrome\Application\chrome.exe"}
    found = app_index.executable_for("chrome", registry=registry, environ={},
                                     exists=lambda path: False, which=lambda name: "")
    assert found == registry["chrome.exe"]


def test_chrome_is_found_in_the_folder_the_installer_uses():
    program = str(Path(r"C:\Program Files", "Google", "Chrome", "Application",
                       "chrome.exe"))
    found = app_index.executable_for(
        "chrome", registry={}, environ={"PROGRAMFILES": r"C:\Program Files"},
        exists=lambda path: path.casefold() == program.casefold(),
        which=lambda name: "")
    assert found.casefold() == program.casefold()


def test_chrome_installed_for_one_user_is_found_too():
    program = str(Path(r"C:\Users\him\AppData\Local", "Google", "Chrome",
                       "Application", "chrome.exe"))
    found = app_index.executable_for(
        "chrome", registry={}, environ={"LOCALAPPDATA": r"C:\Users\him\AppData\Local"},
        exists=lambda path: path.casefold() == program.casefold(),
        which=lambda name: "")
    assert found.casefold() == program.casefold()


def test_a_name_on_the_path_is_found_without_a_shell():
    found = app_index.executable_for(
        "notepad", registry={}, environ={}, exists=lambda path: False,
        which=lambda name: r"C:\Windows\notepad.exe" if name == "notepad.exe" else "")
    assert found == r"C:\Windows\notepad.exe"


def test_a_program_that_is_not_installed_is_not_invented():
    assert app_index.executable_for("definitelynotinstalled", registry={}, environ={},
                                    exists=lambda path: False,
                                    which=lambda name: "") == ""


def test_the_spoken_name_is_translated_to_the_real_executable():
    """'vs code' is Code.exe, not vs code.exe, and the alias table says so."""
    seen = []

    def which(name):
        seen.append(name)
        return r"C:\Program Files\Microsoft VS Code\Code.exe" if name == "Code.exe" else ""

    found = app_index.executable_for("vs code", registry={}, environ={},
                                     exists=lambda path: False, which=which)
    assert found.endswith("Code.exe")
    assert "Code.exe" in seen


def test_the_shortcut_is_still_preferred_over_a_program_path():
    index = {"google chrome": r"C:\Start Menu\Google Chrome.lnk"}
    assert app_index.resolve_app_or_program("chrome", index=index) == index["google chrome"]
