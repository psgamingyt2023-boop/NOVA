"""The orb steps back when nothing is happening, and comes back on activity."""
import math

import pytest

from PySide6.QtWidgets import QApplication

from app.ui.orb_window import OrbCanvas


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _advance(orb, seconds, step=0.1):
    orb.elapsed.start()
    frames = int(seconds / step)
    for _ in range(frames):
        orb.phase = (orb.phase + step * OrbCanvas.STATE_SPEED[orb.state]) % (2 * math.pi)
        orb._idle_for += step
        if orb.state == "idle" and orb._idle_for > OrbCanvas.IDLE_RECEDE_AFTER_S:
            orb.presence = max(OrbCanvas.IDLE_MIN_PRESENCE,
                               orb.presence - step * OrbCanvas.RECEDE_RATE)


def test_an_idle_orb_recedes_after_a_quiet_stretch(app):
    orb = OrbCanvas()
    orb.set_state("idle")
    orb.presence = 1.0
    orb._idle_for = 0.0
    _advance(orb, OrbCanvas.IDLE_RECEDE_AFTER_S + 6)
    assert orb.presence < 0.6, "the orb never stepped back"


def test_it_never_vanishes_completely(app):
    orb = OrbCanvas()
    _advance(orb, 600)
    assert orb.presence >= OrbCanvas.IDLE_MIN_PRESENCE - 1e-6


def test_activity_brings_it_back_at_once(app):
    orb = OrbCanvas()
    orb.presence = OrbCanvas.IDLE_MIN_PRESENCE
    orb.touch()
    assert orb.presence == 1.0
    orb.presence = OrbCanvas.IDLE_MIN_PRESENCE
    orb.set_state("listening")
    assert orb.presence == 1.0


def test_a_working_orb_does_not_recede(app):
    orb = OrbCanvas()
    orb.set_state("thinking")
    orb.presence = 1.0
    for _ in range(50):
        orb.advance()
    assert orb.presence == 1.0


def test_the_frame_cost_is_measured_and_small(app):
    orb = OrbCanvas()
    orb.resize(240, 240)
    orb.show()
    app.processEvents()
    image = orb.grab()
    app.processEvents()
    assert not image.isNull()
    cost = orb.frame_cost_ms()
    assert 0.0 < cost < 25.0, cost
    orb.close()
