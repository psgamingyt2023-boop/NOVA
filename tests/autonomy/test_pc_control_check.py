"""One step he can watch: open a window, and say truthfully whether it appeared."""

from __future__ import annotations

import pytest

from ultron.server import pc_control


def test_without_a_display_it_says_so_instead_of_pretending(monkeypatch) -> None:
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(pc_control.sys, "platform", "linux")
    report = pc_control.self_test()
    assert report["ok"] is False
    assert "no display session" in report["detail"]


def test_with_a_window_it_reports_the_title(monkeypatch) -> None:
    monkeypatch.setattr(pc_control.sys, "platform", "win32")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(pc_control, "_visible_windows", lambda: {})
    monkeypatch.setattr(pc_control, "open_path", lambda target: None)
    monkeypatch.setattr(pc_control, "_wait_for_window", lambda before, key, seconds=8.0: "Untitled - Notepad")

    report = pc_control.self_test()
    assert report["ok"] is True
    assert "Notepad" in report["detail"]
    assert report["window"] == "Untitled - Notepad"


def test_an_app_that_opens_no_window_is_a_failure_not_a_success(monkeypatch) -> None:
    monkeypatch.setattr(pc_control.sys, "platform", "win32")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(pc_control, "_visible_windows", lambda: {})
    monkeypatch.setattr(pc_control, "open_path", lambda target: None)
    monkeypatch.setattr(pc_control, "_wait_for_window", lambda before, key, seconds=8.0: "")

    report = pc_control.self_test()
    assert report["ok"] is False
    assert "no window appeared" in report["detail"]
