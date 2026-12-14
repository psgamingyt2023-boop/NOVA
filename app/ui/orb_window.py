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
    """An atom: a bright nucleus inside three spinning orbits.

    It has to read as alive at a glance and cost almost nothing, because it is
    drawn on an Iris Xe next to everything else. So: no blur filters, no pixmap
    churn, no gradients rebuilt per frame beyond the two small ones the nucleus
    needs, and a hard cap of sixty frames a second. The motion is the state: the
    orbits spin faster, the nucleus pulses harder, and the colour shifts when NOVA
    is listening, thinking or speaking.
    """

    # Frames follow the panel: 60 on an ordinary laptop screen, 120 only if the
    # display really runs that fast. Drawing faster than the screen refreshes
    # costs battery on an Iris Xe and shows nothing for it.
    MIN_FRAME_INTERVAL_MS = 8
    MAX_FRAME_INTERVAL_MS = 20
    STATE_SPEED = {
        "idle": 0.55,
        "listening": 1.9,
        "thinking": 1.35,
        "speaking": 2.1,
        "working": 1.6,
        "approval": 0.75,
        "stopped": 0.3,
        "error": 0.85,
    }
    STATE_COLORS = {
        "idle": (58, 156, 255),
        "listening": (72, 226, 255),
        "thinking": (138, 118, 255),
        "speaking": (96, 214, 255),
        "working": (60, 240, 200),
        "approval": (255, 190, 90),
        "stopped": (150, 168, 192),
        "error": (255, 105, 125),
    }
    # Orbit tilt and squash, in degrees and as a fraction of the radius.
    ORBITS = ((18.0, 0.40), (-52.0, 0.40), (72.0, 0.40))

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.phase = 0.0
        self.state = "idle"
        self._state_mix = 0.0
        self._spin = 0.0
        self.elapsed = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(self._frame_interval())
        self.timer.timeout.connect(self.advance)
        self._color = QColor(*self.STATE_COLORS["idle"])
        self._target = QColor(*self.STATE_COLORS["idle"])

    # -- state ------------------------------------------------------------
    def set_state(self, state):
        state = str(state).strip().lower()
        if state not in self.STATE_COLORS:
            state = "idle"
        if state != self.state:
            self.state = state
            self._state_mix = 0.0
            self._target = QColor(*self.STATE_COLORS[state])
            self.update()
        if self.isVisible():
            self.start_animation()

    def _frame_interval(self):
        """One frame per screen refresh, within sane bounds."""
        try:
            screen = self.screen()
            refresh = float(screen.refreshRate()) if screen is not None else 60.0
        except Exception:                                      # noqa: BLE001
            refresh = 60.0
        if not refresh or refresh < 30:
            refresh = 60.0
        refresh = min(120.0, refresh)
        return int(max(self.MIN_FRAME_INTERVAL_MS,
                       min(self.MAX_FRAME_INTERVAL_MS, round(1000.0 / refresh))))

    def start_animation(self):
        if not self.timer.isActive():
            self.timer.setInterval(self._frame_interval())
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
            dt = min(self.elapsed.restart(), 100) / 1000.0
            speed = self.STATE_SPEED[self.state]
            self.phase = (self.phase + dt * speed) % (2.0 * math.pi)
            # Orbits turn at their own rate, so the whole shape never reads as one
            # flat spinning disc.
            self._spin = (self._spin + dt * speed * 26.0) % 360.0
            if self._state_mix < 1.0:
                self._state_mix = min(1.0, self._state_mix + dt * 3.0)
                start = self._color
                self._color = QColor(
                    int(start.red() + (self._target.red() - start.red()) * self._state_mix),
                    int(start.green() + (self._target.green() - start.green()) * self._state_mix),
                    int(start.blue() + (self._target.blue() - start.blue()) * self._state_mix),
                )
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    # -- drawing ----------------------------------------------------------
    def _orbit_point(self, cx, cy, radius, squash, tilt, angle):
        x = math.cos(angle) * radius
        y = math.sin(angle) * radius * squash
        rad = math.radians(tilt)
        return (cx + x * math.cos(rad) - y * math.sin(rad),
                cy + x * math.sin(rad) + y * math.cos(rad))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        size = float(min(w, h))
        if size < 8:
            return
        colour = self._color
        r, g, b = colour.red(), colour.green(), colour.blue()
        state = self.state
        spin = self._spin

        nucleus_r = size * (0.105 if state != "speaking" else 0.118)
        if state == "speaking":
            # A talking pulse, four beats a second, never a jitter.
            nucleus_r *= 1.0 + 0.10 * math.sin(self.phase * 4.0)
        elif state == "listening":
            nucleus_r *= 1.0 + 0.06 * math.sin(self.phase * 2.4)
        else:
            nucleus_r *= 1.0 + 0.03 * math.sin(self.phase * 0.8)
        orbit_r = size * 0.365

        # Halo. Kept faint on purpose: a bright disc behind the atom turns the
        # whole thing into a blue circle with lines on it, which is what he was
        # looking at before.
        halo = QRadialGradient(cx, cy, size * 0.50)
        halo.setColorAt(0.00, QColor(r, g, b, 20))
        halo.setColorAt(0.45, QColor(r, g, b, 8))
        halo.setColorAt(1.00, QColor(r, g, b, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QRectF(cx - size * .50, cy - size * .50, size, size))
        # A thin corona at the edge, so it still glows without filling in.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(r, g, b, 40), max(0.8, size * 0.005)))
        painter.drawEllipse(QRectF(cx - size * .43, cy - size * .43,
                                   size * .86, size * .86))

        # A slow sonar ring on the two states that need attention.
        if state in ("listening", "thinking"):
            sweep = (self.phase / (2 * math.pi)) % 1.0
            ring_r = orbit_r * (0.55 + 0.85 * sweep)
            alpha = int(120 * (1.0 - sweep))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(r, g, b, max(0, alpha)), max(1.0, size * 0.006)))
            painter.drawEllipse(QRectF(cx - ring_r, cy - ring_r, ring_r * 2, ring_r * 2))

        # Three orbits, each a thin ellipse with a brighter leading arc.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for index, (tilt, squash) in enumerate(self.ORBITS):
            painter.save()
            painter.translate(cx, cy)
            painter.rotate(tilt)
            rect = QRectF(-orbit_r, -orbit_r * squash, orbit_r * 2, orbit_r * 2)
            width = max(0.9, size * 0.0065)
            # The half of the orbit behind the nucleus is dimmer than the half in
            # front of it, which is what makes a flat ellipse read as a 3D ring.
            painter.setPen(QPen(QColor(150, 205, 255, 46), width))
            painter.drawArc(rect, 0, 180 * 16)
            painter.setPen(QPen(QColor(196, 232, 255, 120), width))
            painter.drawArc(rect, 180 * 16, 180 * 16)
            arc_start = int((spin * (1.0 + 0.12 * index) + index * 120) % 360)
            painter.setPen(QPen(QColor(235, 250, 255, 220), width * 1.5))
            painter.drawArc(rect, arc_start * 16, 46 * 16)
            painter.restore()

        # Electrons, one per orbit, each at its own place on the ring.
        for index, (tilt, squash) in enumerate(self.ORBITS):
            angle = math.radians(spin * (1.0 + 0.12 * index) + index * 120.0)
            ex, ey = self._orbit_point(cx, cy, orbit_r, squash, tilt, angle)
            glow = QRadialGradient(ex, ey, max(3.0, size * 0.055))
            glow.setColorAt(0.0, QColor(235, 250, 255, 210))
            glow.setColorAt(0.35, QColor(r, g, b, 120))
            glow.setColorAt(1.0, QColor(r, g, b, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            radius = max(3.0, size * 0.055)
            painter.drawEllipse(QRectF(ex - radius, ey - radius, radius * 2, radius * 2))
            painter.setBrush(QColor(255, 255, 255, 235))
            dot = max(1.3, size * 0.014)
            painter.drawEllipse(QRectF(ex - dot, ey - dot, dot * 2, dot * 2))

        # The nucleus: a hot white centre inside a coloured shell.
        shell = QRadialGradient(cx, cy, nucleus_r * 1.34)
        shell.setColorAt(0.0, QColor(255, 255, 255, 250))
        shell.setColorAt(0.35, QColor(min(255, r + 90), min(255, g + 70),
                                      min(255, b + 30), 240))
        shell.setColorAt(0.75, QColor(r, g, b, 225))
        shell.setColorAt(1.0, QColor(r, g, b, 0))
        painter.setBrush(shell)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QRectF(cx - nucleus_r * 1.34, cy - nucleus_r * 1.34,
                                   nucleus_r * 2.68, nucleus_r * 2.68))
        painter.setBrush(QColor(255, 255, 255, 245))
        painter.drawEllipse(QRectF(cx - nucleus_r * 0.52, cy - nucleus_r * 0.52,
                                   nucleus_r * 1.04, nucleus_r * 1.04))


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
