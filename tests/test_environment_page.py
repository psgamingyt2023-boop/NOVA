"""The page the tray writes when its own page cannot load."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from ultron import diagnostics, ultron_desktop


@pytest.fixture()
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(ultron_desktop, "HOME_DIR", tmp_path)
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    (tmp_path / "desktop-version").write_text("1.2.53\n", encoding="utf-8")
    return tmp_path


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_the_page_says_the_backend_is_not_running_and_names_the_port(home: Path) -> None:
    port = free_port()
    page = ultron_desktop.write_environment_page(["The NOVA server didn't start"], port=port)

    text = page.read_text(encoding="utf-8")
    assert "not running on port %d" % port in text
    assert "The NOVA server didn&#x27;t start" in text or "The NOVA server didn't start" in text
    assert str(home) in text


def test_the_page_carries_the_last_error_line_from_the_log(home: Path) -> None:
    (home / "desktop-services.log").write_text(
        "starting\nERROR: [Errno 98] address already in use\n", encoding="utf-8"
    )

    text = ultron_desktop.write_environment_page([], port=free_port()).read_text(encoding="utf-8")

    assert "address already in use" in text
    assert "desktop-services.log" in text


def test_the_page_has_no_scripts(home: Path) -> None:
    text = ultron_desktop.write_environment_page([], port=free_port()).read_text(encoding="utf-8")

    assert "<script" not in text


def test_it_escapes_what_it_prints(home: Path) -> None:
    (home / "desktop.log").write_text('Error: <img src=x onerror="alert(1)">\n', encoding="utf-8")

    text = ultron_desktop.write_environment_page([], port=free_port()).read_text(encoding="utf-8")

    assert "<img src=x" not in text
    assert "&lt;img src=x" in text


def test_a_snapshot_names_the_directory_it_read(home: Path) -> None:
    facts = diagnostics.snapshot(1234, home)

    assert facts["log_dir"] == str(home)
    assert facts["port"] == 1234
    assert facts["product"] == "NOVA"
