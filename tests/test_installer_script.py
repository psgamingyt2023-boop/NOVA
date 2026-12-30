"""The installer's own order of operations, read from the script.

NSIS only compiles on the Windows runner, so what can be checked here is what the
script says: an upgrade must stop a running NOVA before it copies over its files.
"""

from __future__ import annotations

from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "installer" / "nova.nsi"


def install_section() -> str:
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index('Section "NOVA (required)" SecMain')
    end = text.index("SectionEnd", start)
    return text[start:end]


def test_an_upgrade_stops_the_running_app_before_copying_files() -> None:
    body = install_section()

    assert "taskkill /IM NOVA.exe /F" in body
    assert "taskkill /IM nova-server.exe /F" in body
    # The kill has to come before the first File: after it, the files are already
    # being written over a running exe.
    assert body.index("taskkill /IM NOVA.exe /F") < body.index("File /r")
    assert body.index("taskkill /IM nova-server.exe /F") < body.index("File /r")


def test_it_waits_for_windows_to_release_the_files() -> None:
    body = install_section()

    assert "Sleep" in body
    assert body.index("Sleep") < body.index("File /r")
