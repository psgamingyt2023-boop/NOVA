import math

from PySide6.QtCore import (
    QEasingCurve, QPoint, QPropertyAnimation, Qt, QTimer, Signal, QElapsedTimer
)
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget


class OrbCanvas(QWidget):
    """Compact, time-based NOVA status orb."""

    TARGET_FRAME_INTERVAL_MS = 33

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
        radius = min(self.width(), self.height()) * .29
        radius *= 1 + .025 * math.sin(self.phase)

        glow = QRadialGradient(cx, cy, radius * 1.8)
        glow.setColorAt(0, QColor(20, 110, 255, 72))
        glow.setColorAt(.55, QColor(0, 90, 255, 25))
        glow.setColorAt(1, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPoint(int(cx), int(cy)),
                            int(radius * 1.8), int(radius * 1.8))

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(75, 174, 255, 235), 2.0))
        painter.drawEllipse(QPoint(int(cx), int(cy)),
                            int(radius), int(radius))
        painter.setPen(QPen(QColor(190, 230, 255, 185), 1.0))
        painter.drawEllipse(QPoint(int(cx), int(cy)),
                            int(radius * .78), int(radius * .78))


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
        self.animation.setDuration(260)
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
