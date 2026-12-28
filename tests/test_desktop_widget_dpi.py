"""The orb's "ULTRON" label keeps its size relative to the orb at any display scale."""

from __future__ import annotations

import pytest

ultron_desktop = pytest.importorskip("ultron.ultron_desktop")

DPIS = [96, 120, 144, 168, 192]  # 100%, 125%, 150%, 175%, 200%


def _orb_size(dpi: int) -> int:
    # A 96 px orb scaled to real pixels: the size these font checks are written for.
    return round(96 * dpi / 96)


@pytest.mark.parametrize("dpi", DPIS)
def test_label_font_is_in_pixels(dpi):
    _, size, weight = ultron_desktop.widget_label_font(_orb_size(dpi))
    # Tk scales a positive (point) size by the DPI, which would scale the
    # already DPI-scaled label a second time. A negative size is pixels.
    assert size < 0
    assert weight == "bold"


def test_label_matches_original_look_at_100_percent():
    assert ultron_desktop.widget_label_font(96) == ("Segoe UI", -20, "bold")


@pytest.mark.parametrize("dpi", DPIS)
def test_label_scales_once_with_the_orb(dpi):
    orb = _orb_size(dpi)
    px = -ultron_desktop.widget_label_font(orb)[1]
    base = -ultron_desktop.widget_label_font(96)[1]
    # The label grows with the orb, not with the orb times the DPI again.
    assert px == pytest.approx(base * orb / 96, abs=1)
    # ...and fits the label strip under the orb (0.3 of the orb height).
    assert px < round(orb * 0.3)


def test_old_point_size_would_have_grown_twice():
    # Documents the bug: the old point size at 200% was 31 pt, which Tk draws
    # at 31 * 192/72 = 83 px, far wider than the 192 px orb can hold.
    orb = _orb_size(192)
    old_points = max(10, round(orb * 0.16))
    assert old_points * 192 / 72 > 2 * -ultron_desktop.widget_label_font(orb)[1]


def test_the_orb_grows_while_it_is_listening_and_shrinks_back():
    """He asked for a taskbar-icon orb at rest that grows to about 110 px while it talks.

    Driven here without a main loop: the same _frame the app runs, stepped by hand, so
    the growth is a fact about the widget rather than a hope about the screenshot.
    """
    import time
    import types

    pytest.importorskip("tkinter")
    try:
        import tkinter as tk

        probe = tk.Tk()
        probe.destroy()
    except Exception:  # no display on this machine
        pytest.skip("no display to draw the orb on")

    app = types.SimpleNamespace(
        state="idle",
        level=0.0,
        done=False,
        pilot="",
        pilot_info={},
        s={"widget": True, "widget_pos": None},
        toggle_widget=lambda: None,
    )
    w = ultron_desktop.Widget(app)
    seen: list[int] = []

    def pump(seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            w.root.update()
            time.sleep(0.02)
            if not seen or seen[-1] != w.size:
                seen.append(w.size)

    pump(1.5)
    rest = w.size
    app.state = "speaking"
    app.level = 0.6
    pump(4.0)
    top = w.size
    app.state = "idle"
    app.level = 0.0
    pump(3.0)
    back = w.size
    w.root.destroy()

    assert rest == w.SIZE, "at rest it is a taskbar icon, not a badge"
    assert top == w.BIG, "while it talks it grows to the size he asked for"
    assert back == w.SIZE, "and it goes back down when it is done"
    assert w.BIG >= 100 and w.SIZE <= 40, "about 34 px to about 110 px"
    assert len(seen) > 4, f"the change is a swell, not a jump: {seen}"
