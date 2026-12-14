"""The orb: an atom that reacts, and costs almost nothing to draw."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPoint

from app.ui.orb_window import OrbCanvas


def _canvas(state="idle", size=156):
    app = QApplication.instance() or QApplication([])
    canvas = OrbCanvas()
    canvas.resize(size, size)
    canvas.set_state(state)
    canvas.show()
    app.processEvents()
    canvas._color = canvas._target
    canvas.phase = 2.1
    canvas._spin = 87.0
    return app, canvas


def _pixels(canvas):
    image = QImage(canvas.width(), canvas.height(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    canvas.render(painter, QPoint(0, 0))
    painter.end()
    return image


def test_every_state_is_accepted_and_unknown_ones_fall_back_to_idle():
    app, canvas = _canvas()
    try:
        for state in ("idle", "listening", "thinking", "speaking"):
            canvas.set_state(state)
            assert canvas.state == state
        canvas.set_state("nonsense")
        assert canvas.state == "idle"
    finally:
        canvas.close()
        app.processEvents()


def test_the_atom_actually_draws_something_in_every_state():
    app, canvas = _canvas()
    try:
        for state in ("idle", "listening", "thinking", "speaking"):
            canvas.set_state(state)
            canvas._color = canvas._target
            image = _pixels(canvas)
            bright = 0
            for x in range(0, image.width(), 4):
                for y in range(0, image.height(), 4):
                    if image.pixelColor(x, y).alpha() > 60:
                        bright += 1
            assert bright > 40, (state, bright)
    finally:
        canvas.close()
        app.processEvents()


def test_each_state_looks_different_from_the_others():
    app, canvas = _canvas()
    try:
        seen = {}
        for state in ("idle", "listening", "thinking", "speaking"):
            canvas.set_state(state)
            canvas._color = canvas._target
            canvas.phase = 1.7
            canvas._spin = 60.0
            image = _pixels(canvas)
            reds = greens = blues = count = 0
            for x in range(0, image.width(), 3):
                for y in range(0, image.height(), 3):
                    colour = image.pixelColor(x, y)
                    if colour.alpha() < 40:
                        continue
                    reds += colour.red()
                    greens += colour.green()
                    blues += colour.blue()
                    count += 1
            seen[state] = (reds // count, greens // count, blues // count)
        assert len(set(seen.values())) == len(seen), seen
        # Listening is the cyan one, thinking the violet one.
        assert seen["listening"][2] > seen["listening"][0]
        assert seen["thinking"][0] > seen["idle"][0]
    finally:
        canvas.close()
        app.processEvents()


def test_the_orb_never_draws_faster_than_the_screen_can_show():
    app, canvas = _canvas()
    try:
        interval = canvas._frame_interval()
        assert OrbCanvas.MIN_FRAME_INTERVAL_MS <= interval <= OrbCanvas.MAX_FRAME_INTERVAL_MS
        assert interval >= 8
    finally:
        canvas.close()
        app.processEvents()
