import math

from PySide6.QtCore import (
    QEasingCurve, QPoint, QPropertyAnimation, Qt, QTimer, Signal, QElapsedTimer
)
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget


class OrbCanvas(QWidget):
    """Low-cost, time-based orb animation targeting up to 120 Hz.

    The timer runs only while the orb is visible. Qt and the display compositor
    may deliver fewer frames on slower displays or under system load.
    """

    TARGET_FRAME_INTERVAL_MS = 8

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.phase = 0.0
        self.elapsed = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(self.TARGET_FRAME_INTERVAL_MS)
        self.timer.timeout.connect(self.advance)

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
            # Derive animation phase from elapsed time, not timer tick count,
            # so small scheduling delays do not make the pulse speed drift.
            self.phase = (self.elapsed.elapsed() * 0.0044) % (2 * math.pi)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy = self.width() / 2, self.height() / 2
        radius = min(self.width(), self.height()) * .34
        radius *= 1 + .018 * math.sin(self.phase)

        glow = QRadialGradient(cx, cy, radius * 1.7)
        glow.setColorAt(0, QColor(20, 110, 255, 65))
        glow.setColorAt(.55, QColor(0, 90, 255, 24))
        glow.setColorAt(1, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPoint(int(cx), int(cy)),
                            int(radius * 1.7), int(radius * 1.7))

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(75, 174, 255, 225), 3.2))
        painter.drawEllipse(QPoint(int(cx), int(cy)),
                            int(radius), int(radius))
        painter.setPen(QPen(QColor(175, 225, 255, 165), 1.2))
        painter.drawEllipse(QPoint(int(cx), int(cy)),
                            int(radius * .84), int(radius * .84))


class OrbWindow(QWidget):
    activated = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(260, 190)
        self.canvas = OrbCanvas(self)
        self.canvas.setGeometry(0, 0, 260, 190)
        self.canvas.clicked.connect(self._activate)
        self.animation = None

    def show_animated(self):
        screen = self.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        target = QPoint(
            area.x() + (area.width() - self.width()) // 2,
            area.y() + int(area.height() * .60) - self.height() // 2,
        )
        start = QPoint(target.x(), area.bottom() + 20)
        self.move(start)
        self.show()
        self.canvas.start_animation()
        self.animation = QPropertyAnimation(self, b"pos", self)
        self.animation.setDuration(520)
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
