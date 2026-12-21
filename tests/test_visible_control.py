"""What NOVA does on the PC has to be visible, and it has to land.

Two separate failures lived here. The action was hidden behind a dialog, so nothing
appeared to happen; and typing went into NOVA's own chat box because NOVA had the
keyboard, so the app he meant never received a character.
"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.platform import desktop_automation
from app.platform.desktop_automation import parse_automation_command


def test_the_three_ways_a_person_drives_a_pc_are_understood():
    assert parse_automation_command("type hello there") == ("type_text", {"text": "hello there"})
    assert parse_automation_command("click 300, 400") == (
        "click", {"x": 300, "y": 400, "double": False})
    assert parse_automation_command("double click at 10 20") == (
        "click", {"x": 10, "y": 20, "double": True})
    assert parse_automation_command("press ctrl s") == ("hotkey", {"name": "ctrl s"})
    assert parse_automation_command("switch to notepad") == (
        "focus_window", {"title": "notepad"})


def test_an_ordinary_question_is_not_a_desktop_command():
    for phrase in ("what is the time", "type", "click", "tell me a joke",
                   "how do I open a bank account"):
        assert parse_automation_command(phrase) is None, phrase


def test_typing_goes_back_to_the_window_he_was_in(monkeypatch):
    written = []
    monkeypatch.setattr(desktop_automation, "_pyautogui",
                        lambda: type("A", (), {"write": lambda self, v, interval=0: written.append(v)})())
    monkeypatch.setattr(desktop_automation, "focus_remembered_window", lambda *a, **k: True)
    sentence = desktop_automation.type_into_active_window("hello")
    assert written == ["hello"]
    assert "the window you were last in" in sentence


def test_off_windows_the_helpers_say_so_instead_of_raising():
    """Where there is no Win32, remembering a window is a no-op, not a crash."""
    import sys

    if sys.platform == "win32":
        pytest.skip("Win32 is present on this runner, so there is nothing to be absent")
    assert desktop_automation._windows() is None
    assert desktop_automation.remember_foreground() is False
    assert desktop_automation.focus_remembered_window() is False


def test_on_windows_the_window_helpers_are_real():
    """The build that matters runs on Windows; there they must reach user32."""
    import sys

    if sys.platform != "win32":
        pytest.skip("no Win32 on this runner, so the Windows path cannot be exercised here")
    user32 = desktop_automation._windows()
    assert user32 is not None
    assert hasattr(user32, "GetForegroundWindow")
    assert hasattr(user32, "SetForegroundWindow")
    # Remembering is allowed to succeed or to find nothing, but it must never raise.
    assert desktop_automation.remember_foreground() in (True, False)


def test_the_overlay_shows_the_action_without_stealing_the_click():
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QApplication

    from app.ui import action_overlay

    app = QApplication.instance() or QApplication([])
    action_overlay.reset()
    shown = action_overlay.show_action("Typing into Notepad")
    assert shown is True
    view = action_overlay.overlay()
    assert view.caption() == "Typing into Notepad"
    assert view.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert view.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    action_overlay.show_action("Clicking 300, 400", QPoint(300, 400))
    assert view._point is not None
    app.processEvents()
    assert view.isVisible()
    action_overlay.reset()


def test_nova_has_a_cursor_of_its_own_with_its_name_on_it():
    """His words: like Canva, when more than one person is working."""
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtWidgets import QApplication

    from app.ui import action_overlay

    app = QApplication.instance() or QApplication([])
    action_overlay.reset()
    view = action_overlay.overlay()
    assert view.NAME == "NOVA"

    view.show_action("Clicking 500, 300", QPoint(500, 300))
    app.processEvents()
    # It travels rather than teleports, so it is somewhere on the way, not past the end.
    assert view.cursor_position() is not None
    for _ in range(30):
        view._advance_glide()
    assert view.cursor_position() == QPointF(500.0, 300.0)


def test_the_pointer_goes_away_when_the_action_is_over():
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication

    from app.ui import action_overlay

    app = QApplication.instance() or QApplication([])
    action_overlay.reset()
    view = action_overlay.overlay()
    view.show_action("Typing into your window", QPoint(120, 90))
    assert view.cursor_position() is not None
    view._clear_caption()
    assert view.cursor_position() is None
    assert not view.isVisible(), "a ghost cursor left on his desktop"
    action_overlay.reset()


def test_the_pointer_paints_even_with_no_caption_and_no_click():
    """It had a hole: a bare move painted nothing, because the early return only
    looked at the caption and the click point."""
    from PySide6.QtGui import QImage, QPainter, QColor
    from PySide6.QtWidgets import QApplication

    from app.ui import action_overlay

    app = QApplication.instance() or QApplication([])
    action_overlay.reset()
    view = action_overlay.overlay()
    view.resize(200, 160)
    view.move_cursor_to(60, 40)
    view._glide = 1.0
    canvas = QImage(200, 160, QImage.Format.Format_ARGB32)
    canvas.fill(QColor(10, 12, 20))
    view.render(canvas)
    painted = sum(1 for x in range(40, 110) for y in range(30, 90)
                  if canvas.pixelColor(x, y) != QColor(10, 12, 20))
    assert painted > 50, "the pointer drew nothing at all"
    action_overlay.reset()


def test_the_pointer_is_a_saturated_accent_not_a_pale_marker():
    from PySide6.QtGui import QColor

    from app.ui.action_overlay import ActionOverlay

    colour = ActionOverlay.CURSOR_COLOR
    assert colour.isValid()
    # Saturated blue: plenty of colour, little grey in it.
    assert colour.blue() > 200
    assert colour.blue() - colour.red() > 100
    assert ActionOverlay.NAME == "NOVA"


def test_the_caption_sits_near_the_pointer_rather_than_far_away():
    """The eye is on the pointer; a caption at the bottom of the screen is a second
    place to look."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QImage, QColor
    from PySide6.QtWidgets import QApplication

    from app.ui import action_overlay

    app = QApplication.instance() or QApplication([])
    action_overlay.reset()
    view = action_overlay.overlay()
    view.resize(400, 300)
    view.show_action("Clicking 90, 70", QPoint(90, 70))
    view.resize(400, 300)
    canvas = QImage(400, 300, QImage.Format.Format_ARGB32)
    canvas.fill(QColor(12, 16, 24))
    view.render(canvas)
    # The caption band is drawn under the pointer, in the upper half of the screen.
    lit_below_pointer = sum(
        1 for x in range(80, 300) for y in range(100, 170)
        if canvas.pixelColor(x, y) != QColor(12, 16, 24))
    assert lit_below_pointer > 200, "nothing was drawn near the pointer"
    action_overlay.reset()
