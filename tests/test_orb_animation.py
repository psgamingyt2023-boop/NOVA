import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.ui.orb_window import OrbCanvas


def test_orb_animation_follows_the_screen_and_stays_precise():
    """A frame per refresh: 8 ms on a 120 Hz panel, 16 on an ordinary 60 Hz one."""
    app = QApplication.instance() or QApplication([])
    canvas = OrbCanvas()
    assert 8 <= canvas.timer.interval() <= 20
    assert canvas.timer.interval() == canvas._frame_interval()
    assert canvas.timer.timerType() == Qt.TimerType.PreciseTimer
    canvas.start_animation()
    assert canvas.timer.isActive()
    canvas.stop_animation()
    assert not canvas.timer.isActive()
    canvas.close()
    app.processEvents()



def test_floating_orb_is_taskbar_sized():
    app = QApplication.instance() or QApplication([])
    from app.ui.orb_window import OrbWindow

    orb = OrbWindow()
    assert orb.size().width() == 52
    assert orb.size().height() == 52
    orb.close()
    app.processEvents()


def test_a_state_change_leaves_a_visible_ring_that_fades(monkeypatch):
    """The change should be something he sees, not something he has to notice."""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from app.ui.orb_window import OrbCanvas

    app = QApplication.instance() or QApplication([])
    orb = OrbCanvas()
    orb.resize(240, 240)
    orb.show()
    app.processEvents()
    orb._burst = 0.0
    orb.set_state("thinking")
    assert orb._burst == 1.0
    # Frames at a real 60 Hz, because a tight loop gives microseconds and the
    # burst is measured in seconds.
    monkeypatch.setattr(orb.elapsed, "restart", lambda: 16)
    orb.start_animation()
    for _ in range(10):
        orb._advance_frame()
    assert 0.0 < orb._burst < 1.0, "the burst should be fading, not stuck"
    for _ in range(60):
        orb._advance_frame()
    assert orb._burst == 0.0
    orb.stop_animation()
    orb.close()
    app.processEvents()
