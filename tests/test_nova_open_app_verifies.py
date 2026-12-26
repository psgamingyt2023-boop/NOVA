# NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
"""Opening an app only counts once its window is on screen."""

from __future__ import annotations

from ultron.server import pc_control


def _as_windows(monkeypatch):
    """These tests describe Windows, where a window list exists at all."""
    monkeypatch.setattr(pc_control, "_LINUX", False)
    monkeypatch.setattr(pc_control, "_MAC", False)
    monkeypatch.setattr(pc_control, "_start_menu_shortcuts", lambda: {})
    monkeypatch.setattr(pc_control, "_OPEN_WAIT_S", 0.0)


def test_says_which_window_opened(monkeypatch):
    _as_windows(monkeypatch)
    states = iter([{}, {1: "Calculator"}])  # nothing first, then the app's window
    monkeypatch.setattr(
        pc_control, "_visible_windows", lambda: next(states, {1: "Calculator"})
    )
    monkeypatch.setattr(pc_control, "open_path", lambda path: None)
    monkeypatch.setitem(pc_control._ALIASES, "calculator", "calc.exe")

    said = pc_control.run("open_app", {"name": "Calculator"}, "open calculator")

    assert said.startswith("Opened Calculator")
    assert "Calculator" in said


def test_says_plainly_when_no_window_appears(monkeypatch):
    _as_windows(monkeypatch)
    # Windows, but the app never puts a window up: the answer must not claim it did.
    monkeypatch.setattr(pc_control, "_visible_windows", lambda: {1: "Desktop"})
    monkeypatch.setattr(pc_control, "open_path", lambda path: None)
    monkeypatch.setattr(pc_control, "_running", lambda app: None)
    monkeypatch.setattr(pc_control, "_start_menu_shortcuts", lambda: {})
    monkeypatch.setitem(pc_control._ALIASES, "calculator", "calc.exe")

    said = pc_control.run("open_app", {"name": "Calculator"}, "open calculator")

    assert said.startswith("I started Calculator")
    assert "no window" in said
    assert "look again" in said


def test_a_new_window_with_another_name_still_counts(monkeypatch):
    _as_windows(monkeypatch)
    # Some apps open a window named after the document, not the program.
    seen = iter([{1: "Desktop"}, {1: "Desktop", 2: "Untitled - Notepad"}])
    monkeypatch.setattr(pc_control, "_visible_windows", lambda: next(seen, {1: "Desktop", 2: "Untitled - Notepad"}))
    monkeypatch.setattr(pc_control, "open_path", lambda path: None)
    monkeypatch.setitem(pc_control._ALIASES, "calculator", "calc.exe")

    said = pc_control.run("open_app", {"name": "Calculator"}, "open calculator")

    assert said.startswith("Opened Calculator")
    assert "Untitled - Notepad" in said


def test_off_windows_it_keeps_the_old_answer(monkeypatch):
    _as_windows(monkeypatch)
    # No window list to check: do not invent a failure on a machine we cannot see.
    monkeypatch.setattr(pc_control, "_visible_windows", lambda: {})
    monkeypatch.setattr(pc_control, "open_path", lambda path: None)
    monkeypatch.setitem(pc_control._ALIASES, "calculator", "calc.exe")

    assert pc_control.run("open_app", {"name": "Calculator"}, "open calculator") == (
        "Opened Calculator."
    )
