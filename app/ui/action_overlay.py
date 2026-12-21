"""A small window that shows what NOVA is doing on the PC while it does it.

The complaint behind this file is "it can't visibly control my PC". Acting is only
half of that: an action he cannot see is indistinguishable from nothing happening.
So every desktop action NOVA takes shows a ring where it is about to click and a
line saying what it is doing, and both fade on their own.

It is deliberately passive: no focus, no mouse, nothing to dismiss. It cannot get
in the way of the thing it is describing, and it disappears if it is never used.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget

# Long enough to read, short enough that it is gone before it is in the way.
CAPTION_MS = 2200
RING_MS = 1200
# How long the cursor takes to travel to where it is going. Long enough to follow
# with the eye, short enough that it is not a wait.
GLIDE_MS = 320


class ActionOverlay(QWidget):
    """A click-through layer that draws one ring and one caption at a time."""

    RING_RADIUS = 26
    # The name on the pointer. His words: "like another cursor written NOVA on it,
    # it should look like you know canva when more people are working".
    NAME = "NOVA"
    CURSOR_COLOR = QColor(58, 156, 255)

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
        # The cursor has a position of its own, so it can travel rather than jump.
        self._cursor: QPointF | None = None
        self._cursor_from: QPointF | None = None
        self._cursor_to: QPointF | None = None
        self._glide = 1.0
        self._caption_timer = QTimer(self)
        self._caption_timer.setSingleShot(True)
        self._caption_timer.timeout.connect(self._clear_caption)
        self._ring_timer = QTimer(self)
        self._ring_timer.setInterval(40)
        self._ring_timer.timeout.connect(self._advance_ring)
        self._glide_timer = QTimer(self)
        self._glide_timer.setInterval(16)
        self._glide_timer.timeout.connect(self._advance_glide)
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
            self.move_cursor_to(self._point.x(), self._point.y())
        if self._point is not None:
            self._ring_age = 0.0
            self._ring_timer.start()
        self._caption_timer.start(CAPTION_MS)
        self.show()
        self.raise_()
        self.update()
        return True

    def move_cursor_to(self, x, y):
        """Send the pointer to a point on screen, travelling instead of jumping."""
        target = QPointF(float(x), float(y))
        self._cursor_from = QPointF(self._cursor) if self._cursor is not None else target
        self._cursor_to = target
        if self._cursor is None:
            self._cursor = QPointF(target)
            self._glide = 1.0
        else:
            self._glide = 0.0
            self._glide_timer.start()
        self._cover_screen()
        self.show()
        self.raise_()
        self.update()
        return True

    def cursor_position(self):
        return self._cursor

    def _advance_glide(self):
        step = self._glide_timer.interval() / float(GLIDE_MS)
        self._glide = min(1.0, self._glide + step)
        eased = self._glide * self._glide * (3.0 - 2.0 * self._glide)
        if self._cursor_from is not None and self._cursor_to is not None:
            self._cursor = QPointF(
                self._cursor_from.x() + (self._cursor_to.x() - self._cursor_from.x()) * eased,
                self._cursor_from.y() + (self._cursor_to.y() - self._cursor_from.y()) * eased)
        if self._glide >= 1.0:
            self._glide_timer.stop()
            self._cursor = QPointF(self._cursor_to) if self._cursor_to else self._cursor
        self.update()

    def _advance_ring(self):
        self._ring_age += self._ring_timer.interval() / 1000.0
        if self._ring_age * 1000.0 >= RING_MS:
            self._ring_timer.stop()
            self._point = None
        self.update()

    def _clear_caption(self):
        # The action is over: the caption goes, and so does the pointer that was
        # standing in for it. Leaving a cursor on his desktop would be a ghost.
        self._caption = ""
        self._point = None
        self._cursor = None
        self._cursor_from = None
        self._cursor_to = None
        self._glide_timer.stop()
        self.hide()
        self.update()

    def hide_cursor(self):
        """Take the pointer away when NOVA stops acting."""
        self._cursor = None
        self._cursor_from = None
        self._cursor_to = None
        self._glide_timer.stop()
        if not self._caption and self._point is None:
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
        if self._cursor is not None:
            self._paint_cursor(painter)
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


    def _paint_cursor(self, painter):
        """A pointer with NOVA written on it, the way a shared cursor looks."""
        origin = self._cursor - self.geometry().topLeft()
        tip = QPointF(origin.x(), origin.y())
        path = QPainterPath(tip)
        path.lineTo(tip.x() + 13.0, tip.y() + 13.0)
        path.lineTo(tip.x() + 5.4, tip.y() + 14.2)
        path.lineTo(tip.x() + 9.4, tip.y() + 22.6)
        path.lineTo(tip.x() + 5.6, tip.y() + 24.2)
        path.lineTo(tip.x() + 1.8, tip.y() + 15.9)
        path.lineTo(tip.x() - 1.4, tip.y() + 19.4)
        path.closeSubpath()
        painter.setPen(QPen(QColor(8, 14, 26, 220), 2.0))
        painter.setBrush(QColor(255, 255, 255, 248))
        painter.drawPath(path)

        font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        text = self.NAME
        width = metrics.horizontalAdvance(text) + 16
        height = metrics.height() + 6
        left = tip.x() + 12.0
        top = tip.y() + 24.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.CURSOR_COLOR)
        painter.drawRoundedRect(QRectF(left, top, width, height), 5.0, 5.0)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(QRectF(left, top, width, height),
                         Qt.AlignmentFlag.AlignCenter, text)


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
