"""A small window that shows what NOVA is doing on the PC while it does it.

The complaint behind this file is "it can't visibly control my PC". Acting is only
half of that: an action he cannot see is indistinguishable from nothing happening.
So every desktop action NOVA takes shows a ring where it is about to click and a
line saying what it is doing, and both fade on their own.

It is deliberately passive: no focus, no mouse, nothing to dismiss. It cannot get
in the way of the thing it is describing, and it disappears if it is never used.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

# Long enough to read, short enough that it is gone before it is in the way.
CAPTION_MS = 2200
RING_MS = 1200


class ActionOverlay(QWidget):
    """A click-through layer that draws one ring and one caption at a time."""

    RING_RADIUS = 26

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Tool
                         | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._caption = ""
        self._point: QPoint | None = None
        self._ring_age = 0.0
        self._caption_timer = QTimer(self)
        self._caption_timer.setSingleShot(True)
        self._caption_timer.timeout.connect(self._clear_caption)
        self._ring_timer = QTimer(self)
        self._ring_timer.setInterval(40)
        self._ring_timer.timeout.connect(self._advance_ring)
        self._cover_screen()

    def _cover_screen(self):
        screen = QApplication.primaryScreen()
        if screen is None:
            self.resize(1, 1)
            return
        self.setGeometry(screen.geometry())

    # -- what it shows -----------------------------------------------------
    def show_action(self, caption, point=None):
        """Say what is happening, and mark the spot when there is one."""
        self._caption = str(caption or "")[:120]
        self._cover_screen()
        self._point = QPoint(int(point.x()), int(point.y())) if point is not None else None
        if self._point is not None:
            self._ring_age = 0.0
            self._ring_timer.start()
        self._caption_timer.start(CAPTION_MS)
        self.show()
        self.raise_()
        self.update()
        return True

    def _advance_ring(self):
        self._ring_age += self._ring_timer.interval() / 1000.0
        if self._ring_age * 1000.0 >= RING_MS:
            self._ring_timer.stop()
            self._point = None
        self.update()

    def _clear_caption(self):
        self._caption = ""
        if self._point is None:
            self.hide()
        self.update()

    def caption(self):
        return self._caption

    # -- drawing -----------------------------------------------------------
    def paintEvent(self, event):                                # noqa: N802
        if not self._caption and self._point is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._point is not None:
            centre = self._point - self.geometry().topLeft()
            life = min(1.0, self._ring_age * 1000.0 / RING_MS)
            radius = self.RING_RADIUS * (1.0 + 0.6 * life)
            alpha = int(230 * (1.0 - life))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(96, 214, 255, alpha), 3.0))
            painter.drawEllipse(QRectF(centre.x() - radius, centre.y() - radius,
                                       radius * 2, radius * 2))
            painter.setPen(QPen(QColor(255, 255, 255, alpha), 1.4))
            painter.drawLine(centre.x() - 10, centre.y(), centre.x() + 10, centre.y())
            painter.drawLine(centre.x(), centre.y() - 10, centre.x(), centre.y() + 10)
        if self._caption:
            font = QFont("Segoe UI", 11, QFont.Weight.DemiBold)
            painter.setFont(font)
            metrics = painter.fontMetrics()
            width = metrics.horizontalAdvance(self._caption) + 34
            height = metrics.height() + 18
            left = (self.width() - width) / 2.0
            top = self.height() - height - 72
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(12, 18, 32, 226))
            painter.drawRoundedRect(QRectF(left, top, width, height), height / 2.0,
                                    height / 2.0)
            painter.setPen(QPen(QColor(96, 214, 255, 200), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(left, top, width, height), height / 2.0,
                                    height / 2.0)
            painter.setPen(QColor(226, 244, 255))
            painter.drawText(QRectF(left, top, width, height),
                             Qt.AlignmentFlag.AlignCenter, self._caption)


_OVERLAY: ActionOverlay | None = None


def overlay():
    """One overlay for the app, made the first time something needs showing."""
    global _OVERLAY
    if _OVERLAY is None:
        _OVERLAY = ActionOverlay()
    return _OVERLAY


def show_action(caption, point=None):
    """Show an action on screen. Never raises: a HUD must not break the action."""
    try:
        return overlay().show_action(caption, point)
    except Exception:                                          # noqa: BLE001
        return False


def reset():
    """Forget the overlay, so a test or a rebuilt window starts clean."""
    global _OVERLAY
    if _OVERLAY is not None:
        try:
            _OVERLAY.close()
        except RuntimeError:
            pass
    _OVERLAY = None
