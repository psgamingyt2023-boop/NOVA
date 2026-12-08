"""Animated, low-overhead NOVA energy orb for the desktop and floating HUD."""
import math

from PySide6.QtCore import (
    QEasingCurve, QPoint, QPropertyAnimation, QRectF, Qt, QTimer, Signal,
    QElapsedTimer,
)
from PySide6.QtGui import (
    QColor, QConicalGradient, QPainter, QPen, QRadialGradient,
)
from PySide6.QtWidgets import QWidget


class OrbCanvas(QWidget):
    """State-reactive holographic orb with a fluid, Siri-like energy surface."""

    TARGET_FRAME_INTERVAL_MS = 8
    STATE_SPEED = {
        "idle": 0.55,
        "listening": 1.8,
        "thinking": 1.25,
        "speaking": 2.2,
        "working": 1.55,
        "approval": 0.7,
        "stopped": 0.25,
        "error": 0.8,
    }
    STATE_COLORS = {
        "idle": (42, 145, 255),
        "listening": (65, 220, 255),
        "thinking": (112, 126, 255),
        "speaking": (105, 190, 255),
        "working": (67, 245, 205),
        "approval": (255, 190, 90),
        "stopped": (145, 165, 190),
        "error": (255, 105, 125),
    }

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.phase = 0.0
        self.state = "idle"
        self._state_mix = 0.0
        self.elapsed = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(self.TARGET_FRAME_INTERVAL_MS)
        self.timer.timeout.connect(self.advance)

    def set_state(self, state):
        state = str(state).strip().lower()
        if state not in self.STATE_COLORS:
            state = "idle"
        if state != self.state:
            self.state = state
            self._state_mix = 0.0
            self.update()
        if self.isVisible():
            self.start_animation()

    def start_animation(self):
        if not self.timer.isActive():
            self.elapsed.start()
            self.timer.start()

    def stop_animation(self):
        self.timer.stop()
        self.elapsed.invalidate()

    def advance(self):
        if not self.isVisible():
            self.stop_animation()
            return
        if self.elapsed.isValid():
            dt = min(self.elapsed.restart(), 80) / 1000.0
            speed = self.STATE_SPEED[self.state]
            self.phase = (self.phase + dt * speed * 2.0 * math.pi) % (2 * math.pi)
            self._state_mix = min(1.0, self._state_mix + dt * 2.5)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        size = min(w, h)
        base = size * 0.265
        pulse = 1.0 + 0.035 * math.sin(self.phase)
        radius = base * pulse
        r, g, b = self.STATE_COLORS[self.state]
        breathe = 0.78 + 0.22 * math.sin(self.phase * 0.5)

        # Broad atmospheric halo.
        halo = QRadialGradient(cx, cy, size * 0.49)
        halo.setColorAt(0.0, QColor(r, g, b, int(75 * breathe)))
        halo.setColorAt(0.48, QColor(r, g, b, 30))
        halo.setColorAt(1.0, QColor(r, g, b, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QRectF(cx - size * .49, cy - size * .49,
                                   size * .98, size * .98))

        # Rotating segmented energy ring.
        ring = QConicalGradient(cx, cy, math.degrees(self.phase * 0.55))
        ring.setColorAt(0.00, QColor(225, 250, 255, 0))
        ring.setColorAt(0.16, QColor(185, 235, 255, 210))
        ring.setColorAt(0.34, QColor(r, g, b, 35))
        ring.setColorAt(0.56, QColor(235, 250, 255, 185))
        ring.setColorAt(0.78, QColor(r, g, b, 30))
        ring.setColorAt(1.00, QColor(225, 250, 255, 0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(ring, max(1.2, size * .018)))
        painter.drawEllipse(QRectF(cx - radius * 1.48, cy - radius * 1.48,
                                   radius * 2.96, radius * 2.96))

        # Fine inner orbit.
        painter.setPen(QPen(QColor(185, 230, 255, 95), max(0.8, size * .008)))
        painter.drawEllipse(QRectF(cx - radius * 1.22, cy - radius * 1.22,
                                   radius * 2.44, radius * 2.44))

        # Glass-like luminous core.
        core = QRadialGradient(cx - radius * .28, cy - radius * .34, radius * 1.65)
        core.setColorAt(0.0, QColor(255, 255, 255, 250))
        core.setColorAt(0.16, QColor(205, 242, 255, 245))
        core.setColorAt(0.43, QColor(r, g, b, 235))
        core.setColorAt(0.78, QColor(max(0, r - 22), max(0, g - 50),
                                     min(255, b + 20), 210))
        core.setColorAt(1.0, QColor(7, 24, 64, 225))
        painter.setPen(QPen(QColor(210, 245, 255, 190), max(0.8, size * .009)))
        painter.setBrush(core)
        painter.drawEllipse(QRectF(cx - radius, cy - radius,
                                   radius * 2, radius * 2))

        # State-reactive waveform around the core.
        wave_pen = QPen(QColor(220, 248, 255, 175), max(0.7, size * .007))
        painter.setPen(wave_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        points = []
        count = 96
        amp = size * (0.018 if self.state == "idle" else 0.034)
        for i in range(count + 1):
            angle = (i / count) * math.tau
            ripple = math.sin(angle * 7 + self.phase * 2.2)
            ripple += 0.45 * math.sin(angle * 11 - self.phase * 1.4)
            rr = radius * (1.56 + (amp / max(radius, 1)) * ripple)
            points.append((cx + math.cos(angle) * rr,
                           cy + math.sin(angle) * rr))
        from PySide6.QtGui import QPainterPath
        path = QPainterPath()
        path.moveTo(*points[0])
        for point in points[1:]:
            path.lineTo(*point)
        painter.drawPath(path)


class OrbWindow(QWidget):
    activated = Signal()

    ORB_SIZE = 52

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(self.ORB_SIZE, self.ORB_SIZE)
        self.canvas = OrbCanvas(self)
        self.canvas.setGeometry(0, 0, self.ORB_SIZE, self.ORB_SIZE)
        self.canvas.clicked.connect(self._activate)
        self.animation = None

    def set_state(self, state):
        self.canvas.set_state(state)

    def show_animated(self):
        screen = self.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        target = QPoint(
            area.x() + (area.width() - self.width()) // 2,
            area.bottom() - self.height() + 1,
        )
        start = QPoint(target.x(), area.bottom() + 12)
        self.move(start)
        self.show()
        self.raise_()
        self.canvas.start_animation()
        self.animation = QPropertyAnimation(self, b"pos", self)
        self.animation.setDuration(300)
        self.animation.setStartValue(start)
        self.animation.setEndValue(target)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.start()

    def _activate(self):
        self.hide()
        self.activated.emit()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._activate()
        super().mousePressEvent(event)

    def hideEvent(self, event):
        self.canvas.stop_animation()
        super().hideEvent(event)
