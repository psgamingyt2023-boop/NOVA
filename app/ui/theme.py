"""Low-overhead animated nebula panel for NOVA's voice-first home screen."""
import math

from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QListWidget, QWidget


class NOVAHeroPanel(QWidget):
    """A subtle animated cosmic backdrop; animation runs only while visible."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(184)
        self.setMaximumHeight(230)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.phase = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self._advance)

    def _advance(self):
        self.phase = (self.phase + 0.035) % (math.tau)
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if not self.timer.isActive():
            self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        background = QLinearGradient(0, 0, w, h)
        background.setColorAt(0.0, QColor("#050b1a"))
        background.setColorAt(0.48, QColor("#0b1230"))
        background.setColorAt(1.0, QColor("#100b2a"))
        painter.fillRect(self.rect(), background)

        for x_factor, y_factor, radius, color in (
            (0.18, 0.22, 0.58, QColor(0, 155, 255, 54)),
            (0.82, 0.72, 0.62, QColor(125, 60, 255, 48)),
            (0.52, 0.46, 0.38, QColor(0, 220, 210, 28)),
        ):
            cx = w * x_factor + math.sin(self.phase + x_factor * 5) * 18
            cy = h * y_factor + math.cos(self.phase + y_factor * 4) * 10
            glow = QRadialGradient(cx, cy, min(w, h) * radius)
            glow.setColorAt(0, color)
            glow.setColorAt(1, QColor(color.red(), color.green(), color.blue(), 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(QRectF(cx - w * .45, cy - h, w * .9, h * 2))

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(78, 190, 255, 45), 1.2))
        for index in range(3):
            inset = 22 + index * 16
            rect = QRectF(inset, inset * .45, max(1, w - inset * 2), h - inset * .9)
            painter.drawArc(rect, int((self.phase * 22 + index * 80) * 16), 118 * 16)

        stars = (
            (0.08, .22), (.16, .76), (.27, .16), (.39, .82), (.51, .12),
            (.63, .78), (.74, .2), (.86, .68), (.94, .31), (.32, .54),
            (.7, .48), (.12, .48), (.9, .88), (.55, .9),
        )
        for index, (xf, yf) in enumerate(stars):
            pulse = .5 + .5 * math.sin(self.phase * 2.0 + index * 1.7)
            alpha = int(55 + 130 * pulse)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(155, 225, 255, alpha))
            x = xf * w + math.sin(self.phase + index) * 2.5
            y = yf * h + math.cos(self.phase * .8 + index) * 2.0
            radius = 1.0 + pulse * 1.3
            painter.drawEllipse(int(x), int(y), int(radius * 2), int(radius * 2))

        painter.setPen(QPen(QColor(110, 190, 255, 90), 1))
        painter.drawLine(18, h - 1, w - 18, h - 1)


class EmptyList(QListWidget):
    """A list that says what it will hold while it holds nothing.

    A blank box leaves the user wondering whether the panel is broken. The hint
    is painted in the muted colour and disappears the moment a row arrives, so
    it never competes with real content.
    """

    HINT_COLOR = QColor("#6C819F")

    def __init__(self, hint, parent=None):
        super().__init__(parent)
        self.hint = " ".join(str(hint).split())

    def set_hint(self, hint):
        self.hint = " ".join(str(hint).split())
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.count() or not self.hint:
            return
        painter = QPainter(self.viewport())
        painter.setPen(self.HINT_COLOR)
        rect = self.viewport().rect().adjusted(12, 10, -14, -10)
        painter.drawText(
            rect,
            int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignLeft)
            | int(Qt.AlignmentFlag.AlignTop),
            self.hint,
        )
