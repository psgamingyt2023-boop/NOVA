"""Animated, low-overhead NOVA energy orb for the desktop and floating HUD."""
import math
import time

from PySide6.QtCore import (
    QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRectF, Qt, QTimer, Signal,
    QElapsedTimer,
)
from PySide6.QtGui import (
    QBrush, QColor, QConicalGradient, QLinearGradient, QPainter, QPen,
    QRadialGradient,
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
    # A fourth ring, almost edge-on and turning the other way, so the whole shape
    # reads as a gyroscope rather than a disc with lines on it.
    GYRO = (84.0, 0.16)
    # How long the burst that answers a state change lasts, in seconds.
    BURST_SECONDS = 0.62

    # Each state gets its own body, not just its own colour, so a still frame says
    # which state it is. core and orbit are fractions of the orb's size; halo is the
    # alpha of the bloom; spin multiplies the ring speed.
    STATE_SHAPE = {
        "idle":      {"core": 1.00, "orbit": 0.365, "halo": 18, "spin": 1.00},
        "listening": {"core": 0.84, "orbit": 0.320, "halo": 30, "spin": 1.30},
        "thinking":  {"core": 0.70, "orbit": 0.250, "halo": 34, "spin": 2.10},
        "speaking":  {"core": 0.98, "orbit": 0.420, "halo": 26, "spin": 1.05},
        "working":   {"core": 0.94, "orbit": 0.335, "halo": 26, "spin": 1.45},
        "approval":  {"core": 0.98, "orbit": 0.355, "halo": 26, "spin": 0.70},
        "stopped":   {"core": 0.58, "orbit": 0.285, "halo": 10, "spin": 0.30},
        "error":     {"core": 1.24, "orbit": 0.300, "halo": 36, "spin": 0.45},
    }

    # How long a quiet orb stays at full size before it steps back, and how small
    # it gets. He leaves the app open for hours; a full-size orb on an idle desktop
    # is a lamp left on.
    IDLE_RECEDE_AFTER_S = 45.0
    IDLE_MIN_PRESENCE = 0.42
    RECEDE_RATE = 0.35          # presence units per second

    clicked = Signal()

    def __init__(self, parent=None, embedded=False):
        super().__init__(parent)
        # A floating window can be translucent; a canvas sitting inside a page cannot.
        # On Windows a translucent child widget is painted through a window handle it
        # does not own, which is how a paint turns into an access violation. Embedded
        # means it paints its own background instead.
        self.embedded = bool(embedded)
        if not self.embedded:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.phase = 0.0
        self.presence = 1.0        # 1.0 full size, IDLE_MIN_PRESENCE receded
        self._idle_for = 0.0
        self._last_frame_ms = 0.0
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
        self._burst = 0.0          # 1.0 the instant the state changes, down to 0
        self._gyro = 0.0           # the edge-on ring's own angle
        # The body eases from one state's shape to the next, so a state change is a
        # movement rather than a jump cut. Colour already did this; the shape did not.
        self._shape = dict(self.STATE_SHAPE["idle"])
        self._shape_from = dict(self._shape)
        self._shape_to = dict(self._shape)
        self._input_level = 0.0    # his voice, as measured by the listener
        self._shown_level = 0.0    # the same number, smoothed so it never flickers

    # -- state ------------------------------------------------------------
    def touch(self):
        """Any activity brings the orb back to full presence, at once."""
        self._idle_for = 0.0
        if self.presence < 1.0:
            self.presence = 1.0
            self.update()

    def set_input_level(self, level):
        """How loud he is right now, 0..1. Only listening draws it, so a stale
        number left over from the last time cannot move the orb while it thinks."""
        try:
            level = float(level)
        except (TypeError, ValueError):
            return
        self._input_level = max(0.0, min(1.0, level))

    def set_state(self, state):
        state = str(state).strip().lower()
        if state not in self.STATE_COLORS:
            state = "idle"
        self.touch()
        if state != self.state:
            self.state = state
            self._state_mix = 0.0
            # A ring leaves the core the moment the state changes, so a change is
            # something he sees rather than something he has to notice.
            self._burst = 1.0
            self._target = QColor(*self.STATE_COLORS[state])
            self._shape_from = dict(self._shape)
            self._shape_to = dict(self.STATE_SHAPE.get(state, self.STATE_SHAPE["idle"]))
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
        try:
            self._advance_frame()
        except RuntimeError:
            # The widget went away under a timer tick. Stop rather than paint into a
            # deleted object; nothing on screen is waiting for this frame.
            self.stop_animation()

    def _advance_frame(self):
        if not self.isVisible():
            self.stop_animation()
            return
        if self.elapsed.isValid():
            dt = min(self.elapsed.restart(), 100) / 1000.0
            speed = self.STATE_SPEED[self.state]
            self.phase = (self.phase + dt * speed) % (2.0 * math.pi)
            # Orbits turn at their own rate, so the whole shape never reads as one
            # flat spinning disc.
            shape = self._shape
            self._spin = (self._spin + dt * speed * 26.0 * float(shape["spin"])) % 360.0
            self._gyro = (self._gyro - dt * speed * 9.0) % 360.0
            # His voice is measured twelve times a second and drawn sixty: without
            # this the ring would step. Fast up, slower down, so it follows a word.
            # Fast up, slow down: his voice pushes the ring out at once and it falls
            # back over about a third of a second, the way a level meter does.
            follow = min(1.0, dt * (26.0 if self._input_level > self._shown_level else 3.5))
            self._shown_level += (self._input_level - self._shown_level) * follow
            if self._burst > 0.0:
                self._burst = max(0.0, self._burst - dt / self.BURST_SECONDS)
            # Presence: full while anything is happening, easing down after a
            # quiet stretch, and back to full the moment he touches it.
            if self.state == "idle":
                self._idle_for += dt
                if self._idle_for > self.IDLE_RECEDE_AFTER_S:
                    target = self.IDLE_MIN_PRESENCE
                    if self.presence > target:
                        self.presence = max(target,
                                            self.presence - dt * self.RECEDE_RATE)
            elif self.presence < 1.0:
                self.presence = min(1.0, self.presence + dt * 2.0)
            if self._state_mix < 1.0:
                self._state_mix = min(1.0, self._state_mix + dt * 3.0)
                start = self._color
                # Smoothstep, so the colour arrives instead of snapping at the end.
                eased = self._state_mix * self._state_mix * (3.0 - 2.0 * self._state_mix)
                self._color = QColor(
                    int(start.red() + (self._target.red() - start.red()) * eased),
                    int(start.green() + (self._target.green() - start.green()) * eased),
                    int(start.blue() + (self._target.blue() - start.blue()) * eased),
                )
                self._shape = {
                    key: float(self._shape_from.get(key, 0.0))
                    + (float(self._shape_to.get(key, 0.0)) - float(self._shape_from.get(key, 0.0))) * eased
                    for key in self._shape_to
                }
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        # A canvas that has been shown starts breathing; one that is hidden stops
        # its timer, so a closed window or a hidden tab costs nothing and cannot be
        # painted after it is gone.
        self.start_animation()

    def hideEvent(self, event):
        self.stop_animation()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.stop_animation()
        super().closeEvent(event)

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
        started = time.perf_counter()
        self._paint(event)
        self._last_frame_ms = (time.perf_counter() - started) * 1000.0

    def frame_cost_ms(self) -> float:
        """The last frame's draw cost, so this stays honest on his iGPU."""
        return self._last_frame_ms

    # -- the layers that make it feel alive ---------------------------------
    def _paint_dust(self, painter, cx, cy, orbit_r, r, g, b, size):
        """A slow ring of dust around the whole thing, so it sits in space."""
        painter.setPen(Qt.PenStyle.NoPen)
        for index in range(22):
            # Deterministic pseudo-random: same layout every frame, so nothing flickers.
            seed = (index * 2.399963) % (2.0 * math.pi)
            depth = 0.45 + 0.55 * ((index * 0.618034) % 1.0)
            angle = seed + self._spin * 0.0016 * (0.6 + depth)
            radius = orbit_r * (1.02 + 0.55 * depth)
            x = cx + math.cos(angle) * radius
            y = cy + math.sin(angle) * radius * 0.42
            mote = max(0.8, size * 0.0048 * (0.7 + 0.6 * depth))
            alpha = int((58 + 82 * depth) * self.presence)
            painter.setBrush(QColor(r, g, b, max(0, alpha)))
            painter.drawEllipse(QRectF(x - mote, y - mote, mote * 2, mote * 2))

    def _paint_filaments(self, painter, cx, cy, orbit_r, r, g, b, size, speed):
        """Short energy arcs that whip around the nucleus and fade behind them."""
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for index in range(3):
            start = (self._spin * (0.9 + 0.35 * index) + index * 120.0) % 360.0
            radius = orbit_r * (0.52 + 0.13 * index)
            squash = 0.42 + 0.10 * index
            tilt = -18.0 + index * 27.0
            painter.save()
            painter.translate(cx, cy)
            painter.rotate(tilt)
            rect = QRectF(-radius, -radius * squash, radius * 2, radius * 2 * squash)
            for step in range(5):
                alpha = int((165 - step * 26) * (0.55 + 0.45 * min(1.0, speed)))
                if alpha <= 0:
                    continue
                painter.setPen(QPen(QColor(210, 240, 255, alpha),
                                    max(0.8, size * (0.0055 - step * 0.0007))))
                painter.drawArc(rect, int((start + step * 5.0) * 16) % (360 * 16),
                                max(6, 20 - step * 3) * 16)
            painter.restore()

    def _paint_voice_wave(self, painter, cx, cy, orbit_r, r, g, b, size):
        """While it speaks: a ring of bars that move the way a voice does."""
        bars = 46
        painter.setPen(Qt.PenStyle.NoPen)
        for index in range(bars):
            angle = (index / bars) * 2.0 * math.pi
            # Three sines at unrelated rates: reads as speech, never repeats quickly.
            level = (0.5 + 0.5 * math.sin(self.phase * 7.3 + index * 0.9)) * \
                    (0.6 + 0.4 * math.sin(self.phase * 2.1 + index * 0.31))
            length = orbit_r * (0.04 + 0.15 * level)
            inner = orbit_r * 1.04
            x1 = cx + math.cos(angle) * inner
            y1 = cy + math.sin(angle) * inner
            x2 = cx + math.cos(angle) * (inner + length)
            y2 = cy + math.sin(angle) * (inner + length)
            alpha = int(90 + 110 * level)
            painter.setPen(QPen(QColor(min(255, r + 40), min(255, g + 30), 255, alpha),
                                max(1.2, size * 0.006), Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        painter.setPen(Qt.PenStyle.NoPen)

    def _paint_input_wave(self, painter, cx, cy, orbit_r, r, g, b, size):
        """While it listens: bars around the ring that move with his voice.

        Unlike the speaking wave, these lengths come from the microphone, so a
        silent room is a flat ring and a word pushes it out. That is the whole
        point: he can see it hearing him before it answers.
        """
        level = self._shown_level
        if level <= 0.004:
            return
        bars = 46
        painter.setPen(Qt.PenStyle.NoPen)
        for index in range(bars):
            angle = (index / bars) * 2.0 * math.pi
            jitter = 0.55 + 0.45 * math.sin(self.phase * 3.1 + index * 1.7)
            strength = level * jitter
            length = orbit_r * (0.02 + 0.26 * strength)
            inner = orbit_r * 1.04
            x1 = cx + math.cos(angle) * inner
            y1 = cy + math.sin(angle) * inner
            x2 = cx + math.cos(angle) * (inner + length)
            y2 = cy + math.sin(angle) * (inner + length)
            alpha = int(60 + 175 * min(1.0, strength * 1.6))
            painter.setPen(QPen(QColor(min(255, r + 30), min(255, g + 20), 255, alpha),
                                max(1.2, size * 0.006), Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        painter.setPen(Qt.PenStyle.NoPen)

    def _paint_shockwave(self, painter, cx, cy, orbit_r, size):
        """The moment the state changes: a ring and a set of short rays leaving it."""
        if self._burst <= 0.0:
            return
        travel = 1.0 - self._burst
        radius = orbit_r * (0.5 + 1.7 * travel)
        alpha = int(170 * self._burst)
        if alpha > 0:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(235, 250, 255, alpha), max(1.0, size * 0.005)))
            painter.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))
            for index in range(12):
                angle = (index / 12.0) * 2.0 * math.pi + self._spin * 0.02
                inner = radius * 0.94
                outer = radius * (1.06 + 0.10 * (index % 3))
                painter.setPen(QPen(QColor(200, 235, 255, int(alpha * 0.7)),
                                    max(0.8, size * 0.0035)))
                painter.drawLine(
                    QPointF(cx + math.cos(angle) * inner, cy + math.sin(angle) * inner),
                    QPointF(cx + math.cos(angle) * outer, cy + math.sin(angle) * outer))

    # Below this many pixels the full drawing is not a small orb, it is a bright
    # smudge: dust, filaments and a cage of two rings cannot resolve. At that size
    # the orb draws a simpler body instead, which is what makes a 52 px orb look
    # like the same object rather than its ghost.
    COMPACT_BELOW = 96

    def _paint_compact(self, painter, cx, cy, size, r, g, b):
        """The small orb: a halo, a core, two rings, one arc, and the state's pulse."""
        state = self.state
        core = size * (0.30 + 0.12 * self._shown_level if state == "listening" else 0.30)
        if state == "thinking":
            core *= 1.0 + 0.06 * math.sin(self.phase * 6.0)
        elif state == "speaking":
            core *= 1.0 + 0.14 * math.sin(self.phase * 4.0)
        else:
            core *= 1.0 + 0.04 * math.sin(self.phase * 0.9)
        halo = QRadialGradient(cx, cy, size * 0.52)
        halo.setColorAt(0.0, QColor(r, g, b, 70))
        halo.setColorAt(0.55, QColor(r, g, b, 22))
        halo.setColorAt(1.0, QColor(r, g, b, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QRectF(cx - size * .52, cy - size * .52, size, size))

        painter.setBrush(QColor(min(255, r + 60), min(255, g + 60), 255, 240))
        painter.drawEllipse(QRectF(cx - core / 2, cy - core / 2, core, core))

        # One ring at this size. Two rings plus two arcs is a knot, not an atom.
        ring = size * 0.40
        width = max(1.4, size * 0.032)
        for index, (tilt, squash) in enumerate(((22.0, 0.42),)):
            painter.save()
            painter.translate(cx, cy)
            painter.rotate(tilt)
            rect = QRectF(-ring, -ring * squash, ring * 2, ring * 2 * squash)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(190, 230, 255, 120), width * 0.6))
            painter.drawArc(rect, 0, 360 * 16)
            start = int((self._spin * (1.0 + 0.2 * index) + index * 180) % 360)
            painter.setPen(QPen(QColor(240, 252, 255, 235), width))
            painter.drawArc(rect, start * 16, 70 * 16)
            painter.restore()

        if state == "listening" and self._shown_level > 0.01:
            painter.setPen(QPen(QColor(255, 255, 255, int(60 + 160 * self._shown_level)),
                                max(1.0, size * 0.02)))
            radius = ring * (1.0 + 0.5 * self._shown_level)
            painter.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))
        if state == "error":
            painter.setPen(QPen(QColor(255, 255, 255, 90), max(1.0, size * 0.02)))
            painter.drawLine(QPointF(cx - ring * 0.5, cy), QPointF(cx + ring * 0.5, cy))
        painter.setPen(Qt.PenStyle.NoPen)

    def _paint(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.embedded:
            # Its own background, in the page colour, so nothing shows through and no
            # translucency is involved.
            painter.fillRect(self.rect(), self.palette().window())
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        size = float(min(w, h)) * (0.62 + 0.38 * self.presence)
        if size < 8:
            return
        colour = self._color
        r, g, b = colour.red(), colour.green(), colour.blue()
        if min(w, h) < self.COMPACT_BELOW:
            self._paint_compact(painter, cx, cy, size, r, g, b)
            return
        state = self.state
        spin = self._spin

        shape = self._shape
        nucleus_r = size * 0.105 * float(shape["core"])
        if state == "speaking":
            # A talking pulse, four beats a second, never a jitter.
            nucleus_r *= 1.0 + 0.12 * math.sin(self.phase * 4.0)
        elif state == "listening":
            # The core swells with his actual voice, not with a timer.
            nucleus_r *= (1.0 + 0.07 * math.sin(self.phase * 2.4)
                          + 0.55 * self._shown_level)
        elif state == "thinking":
            # Thinking breathes faster and shallower: it reads as busy, not calm.
            nucleus_r *= 1.0 + 0.05 * math.sin(self.phase * 6.0)
        elif state == "error":
            # Error is a held breath: no pulse at all.
            pass
        else:
            nucleus_r *= 1.0 + 0.03 * math.sin(self.phase * 0.8)
        orbit_r = size * float(shape["orbit"])

        # Halo. Kept faint on purpose: a bright disc behind the atom turns the
        # whole thing into a blue circle with lines on it, which is what he was
        # looking at before.
        halo = QRadialGradient(cx, cy, size * 0.50)
        halo.setColorAt(0.00, QColor(r, g, b, int(shape["halo"])))
        halo.setColorAt(0.45, QColor(r, g, b, int(shape["halo"]) * 2 // 5))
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

        if state == "thinking":
            # Something is clearly happening: a fast arc sweeping a tight inner ring.
            spinner = orbit_r * 0.62
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 90), max(1.4, size * 0.010)))
            painter.drawEllipse(QRectF(cx - spinner, cy - spinner, spinner * 2,
                                       spinner * 2))
            painter.setPen(QPen(QColor(235, 245, 255, 235), max(2.0, size * 0.014)))
            painter.drawArc(QRectF(cx - spinner, cy - spinner, spinner * 2,
                                   spinner * 2), int(spin * 6 * 16) % (360 * 16),
                            90 * 16)
        elif state == "speaking":
            # Speech pushes rings outward, one after another.
            for step in range(2):
                push = ((self.phase / (2 * math.pi)) + step * 0.5) % 1.0
                ring_r = orbit_r * (0.75 + 0.7 * push)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(r, g, b, int(90 * (1.0 - push))),
                                    max(1.0, size * 0.006)))
                painter.drawEllipse(QRectF(cx - ring_r, cy - ring_r,
                                           ring_r * 2, ring_r * 2))

        if state == "listening":
            self._paint_input_wave(painter, cx, cy, orbit_r, r, g, b, size)

        # Breathing: the whole body swells by a percent and a half over about six
        # seconds. Slow enough that it is felt rather than watched.
        breathe = 1.0 + 0.015 * math.sin(self.phase * 0.55)
        size *= breathe
        orbit_r *= breathe

        # A thin cage of two rings, turning against the orbits, for depth.
        for index, (tilt, squash, speed_mul) in enumerate(((96.0, 0.22, -0.4), (-24.0, 0.30, 0.3))):
            painter.save()
            painter.translate(cx, cy)
            painter.rotate(tilt)
            cage_r = orbit_r * (1.16 + 0.10 * index)
            rect = QRectF(-cage_r, -cage_r * squash, cage_r * 2, cage_r * 2 * squash)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(150, 200, 245, 30), max(0.7, size * 0.004)))
            painter.drawArc(rect, 0, 360 * 16)
            painter.setPen(QPen(QColor(205, 235, 255, 85), max(0.9, size * 0.005)))
            painter.drawArc(rect, int((self._spin * speed_mul) * 16) % (360 * 16), 70 * 16)
            painter.restore()

        # Dust and filaments: the quiet layers that make it look like it exists in
        # space rather than on a page.
        self._paint_dust(painter, cx, cy, orbit_r, r, g, b, size)
        self._paint_filaments(painter, cx, cy, orbit_r, r, g, b, size,
                              float(self.STATE_SPEED.get(state, 1.0)))
        if state == "speaking":
            self._paint_voice_wave(painter, cx, cy, orbit_r, r, g, b, size)

        # The burst: two rings leaving the core when the state changes, and a short
        # overshoot of the core itself. One change, one visible answer.
        if self._burst > 0.0:
            self._paint_shockwave(painter, cx, cy, orbit_r, size)
            travel = 1.0 - self._burst
            for step in (0.0, 0.22):
                reach = min(1.0, travel + step)
                ring_r = orbit_r * (0.45 + 1.35 * reach)
                alpha = int(150 * (1.0 - reach) * self._burst)
                if alpha > 0:
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(QColor(235, 250, 255, alpha),
                                        max(1.0, size * 0.007)))
                    painter.drawEllipse(QRectF(cx - ring_r, cy - ring_r,
                                               ring_r * 2, ring_r * 2))
            # An overshoot that settles: fast at the change, easing out. A linear
            # decay reads as a pop, which is the thing this is meant to avoid.
            nucleus_r *= 1.0 + 0.26 * (self._burst ** 1.6)

        # The edge-on gyro ring, turning against the orbits.
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self.GYRO[0])
        gyro_r = orbit_r * 0.98
        gyro_rect = QRectF(-gyro_r, -gyro_r * self.GYRO[1], gyro_r * 2,
                           gyro_r * 2 * self.GYRO[1])
        gyro_width = max(0.8, size * 0.0055)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(170, 220, 255, 34), gyro_width))
        painter.drawArc(gyro_rect, 0, 360 * 16)
        painter.setPen(QPen(QColor(215, 240, 255, 95), gyro_width * 1.4))
        painter.drawArc(gyro_rect, int(self._gyro * 16) % (360 * 16), 54 * 16)
        painter.restore()

        # Motes: a few specks drifting out from the nucleus and fading. Slow enough
        # to read as life, not as a screensaver.
        if state != "error":
            painter.setPen(Qt.PenStyle.NoPen)
            for index in range(7):
                life = ((self.phase / (2 * math.pi)) * 0.55 + index * 0.143) % 1.0
                angle = math.radians(self._spin * 0.35 + index * 51.4)
                radius = orbit_r * (0.30 + 0.95 * life)
                mx = cx + math.cos(angle) * radius
                my = cy + math.sin(angle) * radius * 0.92
                mote = max(0.9, size * 0.006 * (1.0 - 0.4 * life))
                alpha = int(105 * (1.0 - life) * (0.45 + 0.55 * self.presence))
                if alpha > 0:
                    painter.setBrush(QColor(226, 244, 255, alpha))
                    painter.drawEllipse(QRectF(mx - mote, my - mote, mote * 2, mote * 2))

        # Three orbits, each a thin ellipse with a brighter leading arc.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for index, (tilt, squash) in enumerate(self.ORBITS):
            painter.save()
            painter.translate(cx, cy)
            painter.rotate(tilt)
            # On a state change the rings step outward one after another rather than
            # all at once, which is what makes the change feel struck rather than switched.
            push = 1.0 + 0.07 * max(0.0, self._burst - index * 0.16) ** 1.4
            ring_r = orbit_r * push
            rect = QRectF(-ring_r, -ring_r * squash, ring_r * 2, ring_r * 2)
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
            if state == "error":
                # A ring with a piece missing: the shape itself says something broke.
                painter.setPen(QPen(self.palette().window().color(), width * 3.2))
                painter.drawArc(rect, (arc_start + 70) * 16, 34 * 16)
            painter.restore()

        # Electrons, one per orbit, each at its own place on the ring.
        for index, (tilt, squash) in enumerate(self.ORBITS):
            push = 1.0 + 0.07 * max(0.0, self._burst - index * 0.16) ** 1.4
            angle = math.radians(spin * (1.0 + 0.12 * index) + index * 120.0)
            # A short trail behind each electron: three dimmer ghosts along the
            # path it just took. Cheap, and it is what makes the motion read.
            painter.setPen(Qt.PenStyle.NoPen)
            for step in (0.10, 0.06, 0.03):
                tx, ty = self._orbit_point(
                    cx, cy, orbit_r * push, squash, tilt, angle - math.radians(26.0 * step * 10))
                ghost = max(1.2, size * 0.011)
                painter.setBrush(QColor(220, 244, 255, int(90 * step * 10)))
                painter.drawEllipse(QRectF(tx - ghost, ty - ghost, ghost * 2, ghost * 2))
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
        # Two thin streaks through the core: the last thing that makes it read as a
        # light source rather than a circle.
        streak = nucleus_r * 2.6
        for angle, alpha in ((0.0, 165), (90.0, 110)):
            painter.save()
            painter.translate(cx, cy)
            painter.rotate(angle + math.sin(self.phase * 0.4) * 6.0)
            # A gradient, so the light fades out of the core instead of ending in a
            # hard line that reads as a grid axis.
            flare = QLinearGradient(-streak, 0.0, streak, 0.0)
            flare.setColorAt(0.0, QColor(min(255, r + 60), min(255, g + 60),
                                         min(255, b + 40), 0))
            flare.setColorAt(0.5, QColor(min(255, r + 60), min(255, g + 60),
                                         min(255, b + 40), alpha))
            flare.setColorAt(1.0, QColor(min(255, r + 60), min(255, g + 60),
                                         min(255, b + 40), 0))
            painter.setPen(QPen(QBrush(flare), max(1.0, size * 0.006)))
            painter.drawLine(QPointF(-streak, 0.0), QPointF(streak, 0.0))
            painter.restore()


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
