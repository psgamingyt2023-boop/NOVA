"""The orb he asked to be rebuilt: a body of grains, and it has to draw.

These are the checks that can be made without eyes: every state is accepted and
changes the body, the surface the window uses is all there, a frame is cheap enough
to animate, and an unknown state falls back to idle instead of raising.
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QImage, QPainter, QColor
from PySide6.QtWidgets import QApplication, QWidget

from app.ui.orb_grains import GRAINS, GrainOrb, STATES


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _painted(orb, app):
    image = QImage(orb.width(), orb.height(), QImage.Format.Format_RGB32)
    image.fill(QColor(8, 12, 22))
    painter = QPainter(image)
    orb.render(painter, orb.rect().topLeft(), orb.rect(),
               QWidget.RenderFlag.DrawChildren)
    painter.end()
    return image


def test_every_state_is_a_state_the_orb_knows(app):
    assert set(STATES) == {"idle", "listening", "thinking", "speaking", "working",
                           "error", "done"}


def test_the_orb_draws_something_in_every_state(app):
    orb = GrainOrb()
    orb.resize(240, 240)
    try:
        for state in STATES:
            orb.set_state(state)
            for _ in range(12):
                orb.advance()
            image = _painted(orb, app)
            colours = {image.pixelColor(x, y).name()
                       for x in range(0, 240, 12) for y in range(0, 240, 12)}
            assert len(colours) > 3, state
    finally:
        orb.close()


def test_a_state_it_does_not_know_falls_back_to_idle(app):
    orb = GrainOrb()
    orb.set_state("confused")
    assert orb.state == "idle"


def test_a_frame_is_cheap_enough_to_animate(app):
    orb = GrainOrb()
    orb.resize(260, 260)
    try:
        for _ in range(5):
            orb.advance()
        assert orb.frame_cost_ms() < 60.0
    finally:
        orb.close()


def test_the_surface_the_window_uses_is_all_there(app):
    orb = GrainOrb()
    for name in ("set_state", "set_input_level", "set_voice_level", "touch",
                 "start_animation", "stop_animation", "frame_cost_ms", "advance"):
        assert callable(getattr(orb, name)), name
    assert hasattr(orb, "clicked")
    assert GRAINS >= 1000
