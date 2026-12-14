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
