"""NOVA's orb, rebuilt as what OpenUltron's actually is: a cloud of grains.

The orb he called trash was drawn from shapes: rings, arcs, a glowing ball. What
OpenUltron draws is a body made of about a hundred thousand points of dust that
kneads when idle, folds into sheets while it thinks, locks into counter-rotating
rings while a tool runs, and scatters into wisps on an error. The look comes from the
points, not from the outline, and that is what this widget is: a grain cloud with a
light inside it.

It is drawn with Qt's painter rather than a WebGL2 shader. That is a real difference
and it is stated rather than hidden: a laptop with an Intel iGPU runs a few thousand
painted grains at the frame rate this needs, not a hundred thousand through a GPU
shader. What carries over is the body, the states and the light; what does not is the
raw grain count. `GRAINS` is the budget, and the drawing cost is measured per frame so
the number can be lowered on a machine that cannot keep up.
"""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QElapsedTimer, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

# How many grains the body is made of at full size. Enough to read as a cloud rather
# than as dots, few enough to paint on a CPU at thirty frames a second.
GRAINS = 2400
# A slower, more organic pace than a screen animation: this is a presence, not a
# spinner. The reference loop OpenUltron uses is 24 seconds.
LOOP_SECONDS = 24.0
FRAME_MS = 33

# Each state is a colour, a shape and a movement, the way the reference states are.
STATES = {
    "idle":     {"color": (58, 140, 255), "spread": 1.00, "fold": 0.00, "ring": 0.00,
                 "heat": 0.10, "drift": 0.35},
    "listening": {"color": (86, 200, 255), "spread": 1.06, "fold": 0.00, "ring": 0.20,
                  "heat": 0.24, "drift": 0.55},
    "thinking": {"color": (120, 160, 255), "spread": 0.96, "fold": 0.85, "ring": 0.00,
                 "heat": 0.42, "drift": 0.90},
    "speaking": {"color": (96, 190, 255), "spread": 1.04, "fold": 0.10, "ring": 0.10,
                 "heat": 0.34, "drift": 0.70},
    "working":  {"color": (140, 150, 255), "spread": 0.98, "fold": 0.20, "ring": 1.00,
                 "heat": 0.50, "drift": 0.60},
    "error":    {"color": (255, 116, 96), "spread": 1.18, "fold": 0.00, "ring": 0.00,
                 "heat": 0.66, "drift": 0.20},
    "done":     {"color": (255, 196, 120), "spread": 1.02, "fold": 0.00, "ring": 0.30,
                 "heat": 0.60, "drift": 0.40},
}


class GrainOrb(QWidget):
    """The body: grains on a shell, lit from inside, moving by state."""

    # The page around it treats the orb as the way in, so it has to be clickable.
    clicked = Signal()

    def __init__(self, parent=None, embedded=True, grains=GRAINS):
        super().__init__(parent)
        self.embedded = bool(embedded)
        # No background of its own in either case: the page behind an embedded orb is
        # already painted, and a window behind a floating one is what should show
        # through. Without this the orb sat on a faint square of its own palette.
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        if not self.embedded:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(120, 120)
        self.state = "idle"
        self._target = dict(STATES["idle"])
        self._mix = {key: float(value) for key, value in STATES["idle"].items()
                     if isinstance(value, (int, float))}
        self._colour = QColor(*STATES["idle"]["color"])
        self._target_colour = QColor(*STATES["idle"]["color"])
        self._input_level = 0.0
        self._shown_level = 0.0
        self._amp = 0.0
        self._burst = 0.0
        self.elapsed = QElapsedTimer()
        self.elapsed.start()
        self._last_frame_ms = 0.0
        self._frames = 0
        # Every grain keeps its own place on the shell and its own rhythm, so the
        # cloud never repeats the same shape twice.
        rng = random.Random(20261226)
        self._grains = []
        for index in range(max(200, int(grains))):
            # A Fibonacci sphere: even coverage without clumps at the poles.
            z = 1.0 - 2.0 * (index + 0.5) / max(1, int(grains))
            radius = math.sqrt(max(0.0, 1.0 - z * z))
            theta = math.pi * (1.0 + 5 ** 0.5) * index
            self._grains.append((
                math.cos(theta) * radius, z, math.sin(theta) * radius,
                rng.random() * math.tau,          # its own phase
                0.55 + rng.random() * 0.9,        # its own speed
                0.35 + rng.random() * 0.65,       # how bright it can get
            ))
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(FRAME_MS)
        self.timer.timeout.connect(self.advance)
        self._animate = False

    # -- the same surface the old canvas had ---------------------------------
    def set_state(self, state):
        state = str(state or "").strip().lower()
        if state not in STATES:
            state = "idle"
        if state == self.state:
            return
        self.state = state
        self._target = dict(STATES[state])
        self._target_colour = QColor(*STATES[state]["color"])
        # A state change is a movement, not a cut: the flush is the burst.
        self._burst = 1.0
        self.update()

    def set_input_level(self, level):
        try:
            level = float(level)
        except (TypeError, ValueError):
            return
        self._input_level = max(0.0, min(1.0, level))

    def set_voice_level(self, level):
        """NOVA's own voice, so the body moves while it speaks."""
        try:
            self._amp = max(0.0, min(1.0, float(level)))
        except (TypeError, ValueError):
            pass

    def touch(self):
        self._burst = max(self._burst, 0.4)
        self.update()

    def start_animation(self):
        self._animate = True
        if not self.elapsed.isValid():
            self.elapsed.start()
        self.timer.start()

    def stop_animation(self):
        self._animate = False
        self.timer.stop()

    def frame_cost_ms(self):
        return self._last_frame_ms

    def advance(self):
        """One frame of movement, and the colour easing towards its target."""
        started = QElapsedTimer()
        started.start()
        for key in ("spread", "fold", "ring", "heat", "drift"):
            current = self._mix[key]
            self._mix[key] = current + (self._target[key] - current) * 0.12
        self._colour = QColor(
            int(self._colour.red() + (self._target_colour.red() - self._colour.red()) * 0.10),
            int(self._colour.green() + (self._target_colour.green() - self._colour.green()) * 0.10),
            int(self._colour.blue() + (self._target_colour.blue() - self._colour.blue()) * 0.10),
        )
        self._shown_level += (self._input_level - self._shown_level) * 0.25
        self._burst = max(0.0, self._burst - 0.03)
        self._frames += 1
        self._last_frame_ms = started.nsecsElapsed() / 1_000_000.0
        self.update()

    # -- drawing ------------------------------------------------------------
    def paintEvent(self, event):                                # noqa: N802
        started = QElapsedTimer()
        started.start()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        size = min(self.width(), self.height())
        if size <= 0:
            return
        centre = QPointF(self.width() / 2.0, self.height() / 2.0)
        radius = size * 0.42
        t = self.elapsed.elapsed() / 1000.0 if self.elapsed.isValid() else 0.0
        phase = (t % LOOP_SECONDS) / LOOP_SECONDS

        self._paint_light(painter, centre, radius)
        self._paint_grains(painter, centre, radius, phase, t)
        self._paint_synapses(painter, centre, radius, phase, t)
        self._last_frame_ms = started.nsecsElapsed() / 1_000_000.0

    def _paint_light(self, painter, centre, radius):
        """The light inside the body: it is what the grains are lit by.

        The glow stops inside the widget on purpose. A gradient that reaches the edge
        is clipped there, and a clipped glow is a visible square behind the orb.
        """
        reach = min(radius * 1.5, min(self.width(), self.height()) / 2.0 - 1.0)
        glow = QRadialGradient(centre, reach)
        colour = self._colour
        glow.setColorAt(0.0, QColor(255, 255, 255, 210))
        glow.setColorAt(0.18, QColor(colour.red(), colour.green(), colour.blue(), 170))
        glow.setColorAt(0.45, QColor(colour.red(), colour.green(), colour.blue(), 46))
        glow.setColorAt(1.0, QColor(colour.red(), colour.green(), colour.blue(), 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(centre, reach, reach)

    def _grain_position(self, centre, grain, radius, phase, t):
        """Where one grain is this frame, by state."""
        x, y, z, offset, speed, _bright = grain
        angle = phase * math.tau * speed + offset
        spread = self._mix["spread"]
        fold = self._mix["fold"]
        ring = self._mix["ring"]
        drift = self._mix["drift"]
        # Idle: the body kneads, slowly and unevenly.
        knead = 1.0 + 0.055 * math.sin(angle * 1.7) * drift
        # Thinking: the cloud folds into sheets that curl round the core.
        if fold > 0.0:
            sheet = math.sin(y * 5.2 + angle * 0.7)
            y = y * (1.0 - 0.55 * fold) + 0.42 * fold * sheet
        # A tool running: two counter-rotating rings instead of a ball.
        if ring > 0.0:
            # Blended, not switched: at a little ring the body is still a ball, and the
            # rings only take over as the amount rises. Snapping to a flat disc at the
            # first hint of ring is what made the listening state look like a plate.
            # Two rings, tilted opposite ways, so the shape reads as two rings and not
            # as one flat bar: the tilt is what the eye uses to tell them apart.
            upper = y >= 0
            ring_angle = math.atan2(z, x) + (angle if upper else -angle) * 0.6
            ring_radius = 0.86 + 0.06 * math.sin(angle * 2.0)
            tilt = 0.42 if upper else -0.42
            ring_x = math.cos(ring_angle) * ring_radius
            ring_z = math.sin(ring_angle) * ring_radius
            x = x * (1.0 - ring) + ring_x * ring
            z = z * (1.0 - ring) + ring_z * ring
            y = y * (1.0 - ring) + math.sin(tilt) * ring_z * ring * 0.9
        # His voice pushes the surface out; NOVA's own voice ripples it.
        breathe = 1.0 + 0.30 * self._shown_level * math.sin(angle * 3.1)
        speak = 1.0 + 0.16 * self._amp * math.sin(angle * 9.0 - t * 6.0)
        # An error scatters the body; a finished task sends one pulse outwards.
        scatter = 1.0 + 0.35 * (1.0 if self.state == "error" else 0.0)
        flush = 1.0 + 0.5 * self._burst * (0.4 + 0.6 * abs(math.sin(angle)))
        scale = radius * spread * knead * breathe * speak * scatter * flush
        return centre.x() + x * scale, centre.y() + y * scale, z

    def _paint_grains(self, painter, centre, radius, phase, t):
        colour = self._colour
        heat = self._mix["heat"]
        painter.setPen(Qt.PenStyle.NoPen)
        for grain in self._grains:
            x, y, z = self._grain_position(centre, grain, radius, phase, t)
            # Depth decides size and brightness: the front of the body reads brighter,
            # which is what makes it look like a volume rather than a disc.
            depth = (z + 1.0) / 2.0
            bright = 0.25 + 0.75 * depth
            alpha = int(28 + 150 * bright * grain[5])
            size = 0.7 + 1.9 * depth
            tone = QColor(
                min(255, int(colour.red() * (0.55 + 0.9 * bright) + 60 * heat)),
                min(255, int(colour.green() * (0.55 + 0.9 * bright) + 40 * heat)),
                min(255, int(colour.blue() * (0.60 + 0.8 * bright) + 30 * heat)),
                max(0, min(255, alpha)),
            )
            painter.setBrush(tone)
            painter.drawEllipse(QPointF(x, y), size, size)

    def _paint_synapses(self, painter, centre, radius, phase, t):
        """A web of a few connections that fire, the way the reference has neurons."""
        colour = self._colour
        count = 26
        points = []
        for index in range(count):
            angle = phase * math.tau * 0.6 + index * math.tau / count
            depth = math.sin(angle * 1.7 + t * 0.4)
            radius_here = radius * (0.32 + 0.22 * (0.5 + 0.5 * depth))
            points.append(QPointF(centre.x() + math.cos(angle) * radius_here,
                                  centre.y() + math.sin(angle) * radius_here * 0.92))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for index, point in enumerate(points):
            partner = points[(index * 7 + 3) % count]
            fire = 0.5 + 0.5 * math.sin(t * 2.2 + index)
            if fire < 0.72:
                continue
            pen = QPen(QColor(colour.red(), colour.green(), colour.blue(),
                              int(26 + 70 * (fire - 0.72) / 0.28)), 0.9)
            painter.setPen(pen)
            path = QPainterPath(point)
            path.quadTo(centre, partner)
            painter.drawPath(path)

    # -- presence -----------------------------------------------------------
    def showEvent(self, event):                                 # noqa: N802
        super().showEvent(event)
        if not self.elapsed.isValid():
            self.elapsed.start()
        self.start_animation()

    def mousePressEvent(self, event):                           # noqa: N802
        self.clicked.emit()
        super().mousePressEvent(event)

    def hideEvent(self, event):                                 # noqa: N802
        self.stop_animation()
        super().hideEvent(event)


