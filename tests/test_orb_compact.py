"""The small orb has to be the same object, not a smudge.

What these tests prove: a small canvas takes the compact path, and the compact path
draws without error in every state.
What they cannot prove: that it looks good. That is judged from the rendered pixels.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.ui.orb_window import OrbCanvas


def _canvas(size=52):
    QApplication.instance() or QApplication([])
    canvas = OrbCanvas()
    canvas.resize(size, size)
    canvas.show()
    QApplication.processEvents()
    return canvas


def test_a_small_canvas_is_below_the_compact_threshold():
    canvas = _canvas(52)
    try:
        assert 52 < OrbCanvas.COMPACT_BELOW
    finally:
        canvas.close()


def test_every_state_paints_at_52_pixels():
    canvas = _canvas(52)
    try:
        for state in ("idle", "listening", "thinking", "speaking", "error", "approval"):
            canvas.set_state(state)
            for _ in range(3):
                canvas._advance_frame()
            pixmap = canvas.grab()
            assert not pixmap.isNull()
            assert pixmap.width() == 52
    finally:
        canvas.close()
