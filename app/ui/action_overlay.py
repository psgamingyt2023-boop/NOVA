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
# A short tail behind the pointer while it travels, so the eye can follow it across a
# busy screen. Three ghosts is enough to read as movement and few enough not to smear.
TRAIL_POINTS = 3


class ActionOverlay(QWidget):
    """A click-through layer that draws one ring and one caption at a time."""

    RING_RADIUS = 26
    # The name on the pointer. His words: "like another cursor written NOVA on it,
    # it should look like you know canva when more people are working".
    NAME = "NOVA"
    CURSOR_COLOR = QColor(41, 98, 255)      # a saturated blue, not a pale tint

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
        self._trail: list[QPointF] = []
        self._press = 0.0          # 1.0 at the instant of a click, down to 0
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
        """Cover every screen, so a click on a second monitor is not invisible.

        The layer is one rectangle over the whole virtual desktop: on a laptop with an
        external screen, the primary screen alone would silently drop half the work.
        """
        from PySide6.QtGui import QGuiApplication

        screens = QGuiApplication.screens()
        if not screens:
            self.resize(1, 1)
            return
        union = screens[0].geometry()
        for screen in screens[1:]:
            union = union.united(screen.geometry())
        if self.geometry() != union:
            self.setGeometry(union)

    # -- what it shows -----------------------------------------------------
    def show_action(self, caption, point=None):
        """Say what is happening, and mark the spot when there is one."""
        self._caption = str(caption or "")[:120]
        self._cover_screen()
        self._point = QPoint(int(point.x()), int(point.y())) if point is not None else None
        if self._point is not None:
            self.move_cursor_to(self._point.x(), self._point.y())
            self._ring_age = 0.0
            self._press = 1.0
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
        # Ease-out: quick to leave, slow to arrive, the way a hand moves to a target.
        eased = 1.0 - (1.0 - self._glide) ** 3
        if self._cursor_from is not None and self._cursor_to is not None:
            self._cursor = QPointF(
                self._cursor_from.x() + (self._cursor_to.x() - self._cursor_from.x()) * eased,
                self._cursor_from.y() + (self._cursor_to.y() - self._cursor_from.y()) * eased)
        if self._cursor is not None:
            self._trail.append(QPointF(self._cursor))
            del self._trail[:-TRAIL_POINTS]
        if self._glide >= 1.0:
            self._glide_timer.stop()
            self._cursor = QPointF(self._cursor_to) if self._cursor_to else self._cursor
        self.update()

    def _advance_ring(self):
        step = self._ring_timer.interval() / 1000.0
        self._ring_age += step
        self._press = max(0.0, self._press - step / (RING_MS / 1000.0))
        if self._ring_age * 1000.0 >= RING_MS:
            self._ring_timer.stop()
            self._point = None
            self._press = 0.0
        self.update()

    def _clear_caption(self):
        # The action is over: the caption goes, and so does the pointer that was
        # standing in for it. Leaving a cursor on his desktop would be a ghost.
        self._caption = ""
        self._point = None
        self._cursor = None
        self._cursor_from = None
        self._cursor_to = None
        self._trail = []
        self._glide_timer.stop()
        self.hide()
        self.update()

    def trail(self):
        """The ghosts behind the pointer, oldest first. Read by the tests."""
        return list(self._trail)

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
        if not self._caption and self._point is None and self._cursor is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._point is not None:
            self._paint_ripple(painter, self._point - self.geometry().topLeft())
        if self._cursor is not None:
            self._paint_cursor(painter)
        if self._caption:
            font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
            painter.setFont(font)
            metrics = painter.fontMetrics()
            width = metrics.horizontalAdvance(self._caption) + 34
            height = metrics.height() + 18
            if self._cursor is not None:
                # Near the pointer, where the eye already is, and never off the edge.
                origin = self._cursor - self.geometry().topLeft()
                left = origin.x() + 22.0
                top = origin.y() + 62.0
                left = max(12.0, min(left, self.width() - width - 12.0))
                top = max(12.0, min(top, self.height() - height - 12.0))
            else:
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


    def _cursor_path(self, tip, scale=1.0):
        """The arrow, drawn as a real pointer rather than a marker.

        Proportions are the ones a system pointer uses: a tall narrow head, a stem,
        and a notch where the stem meets the tail, so it reads as a cursor at a
        glance and not as an icon.
        """
        def point(dx, dy):
            return QPointF(tip.x() + dx * scale, tip.y() + dy * scale)

        # The classic pointer, in the proportions a system cursor uses: a narrow head
        # with a barb on the right, a short stem, and a tail that stops where the name
        # begins. Drawn at 1.5x the classic 13x21 grid so it is comfortable at 100%.
        for dx, dy in ((0.0, 0.0), (0.0, 18.0), (4.2, 13.9), (7.0, 20.4),
                       (9.8, 19.2), (7.1, 12.7), (12.6, 12.1)):
            if dx == 0.0 and dy == 0.0:
                path = QPainterPath(point(dx * 1.5, dy * 1.5))
            else:
                path.lineTo(point(dx * 1.5, dy * 1.5))
        path.closeSubpath()
        return path

    def _paint_cursor(self, painter):
        """NOVA's pointer: a filled arrow in its own colour, name on a pill, shadow.

        The look he is asking for is Canva's shared cursor: something that reads as a
        person's pointer on the machine, not a crosshair. So: solid fill, a white
        keyline so it survives both a dark app and a white document, a soft shadow
        under the whole thing, and the name on a pill in the same colour.
        """
        origin = self._cursor - self.geometry().topLeft()
        tip = QPointF(origin.x(), origin.y())
        # A small dip while the click lands, so the press is felt as well as seen.
        press = 1.0 - 0.10 * self._press
        path = self._cursor_path(tip, scale=press)

        accent = self.CURSOR_COLOR
        # Soft shadow: a few offset copies at low alpha, which is cheaper than a
        # blur and reads the same at this size.
        painter.setPen(Qt.PenStyle.NoPen)
        for offset, alpha in ((3.0, 26), (2.0, 40), (1.0, 54)):
            shadow = QPainterPath()
            shadow.addPath(self._translated(path, offset * 0.9, offset))
            painter.setBrush(QColor(4, 10, 22, alpha))
            painter.drawPath(shadow)

        # The tail: older positions, smaller and fainter, so the path is visible.
        for index, point in enumerate(self._trail):
            ghost = self._cursor_path(QPointF(point.x() - self.geometry().left(),
                                              point.y() - self.geometry().top()),
                                      scale=0.5 + 0.12 * index)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(accent.red(), accent.green(), accent.blue(),
                                    18 + 22 * index))
            painter.drawPath(ghost)

        painter.setBrush(accent)
        # A dark hairline outside, then a light keyline inside: one of the two reads on
        # any background, which is why a shared cursor is drawn this way.
        painter.setPen(QPen(QColor(9, 15, 27, 150), 3.0, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.MiterJoin))
        painter.drawPath(path)
        painter.setPen(QPen(QColor(255, 255, 255, 235), 1.2, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.MiterJoin))
        painter.drawPath(path)

        # The name, on a pill that starts where the pointer's tail ends.
        font = QFont("Segoe UI", 10, QFont.Weight.Bold)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        text = self.NAME
        height = 24.0
        width = max(54.0, float(metrics.horizontalAdvance(text)) + 22.0)
        left = tip.x() + 14.0
        top = tip.y() + 20.0
        pill = QRectF(left, top, width, height)
        for offset, alpha in ((3.0, 30), (2.0, 44), (1.0, 58)):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(4, 10, 22, alpha))
            painter.drawRoundedRect(pill.translated(offset * 0.6, offset),
                                    height / 2.0, height / 2.0)
        painter.setBrush(accent)
        painter.setPen(QPen(QColor(255, 255, 255, 235), 1.2))
        painter.drawRoundedRect(pill, height / 2.0, height / 2.0)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)

    @staticmethod
    def _translated(path, dx, dy):
        moved = QPainterPath(path)
        moved.translate(dx, dy)
        return moved

    def _paint_ripple(self, painter, centre):
        """The click: rings that leave the tip, not circles around a point."""
        if self._press <= 0.0:
            return
        life = 1.0 - self._press
        for step, delay in ((0.0, 0.0), (0.55, 0.28)):
            progress = max(0.0, min(1.0, life - delay))
            if progress <= 0.0:
                continue
            radius = 6.0 + 30.0 * progress
            alpha = int(190 * (1.0 - progress))
            if alpha <= 0:
                continue
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, alpha), 2.4))
            painter.drawEllipse(QRectF(centre.x() - radius, centre.y() - radius,
                                       radius * 2, radius * 2))
            painter.setPen(QPen(QColor(self.CURSOR_COLOR.red(), self.CURSOR_COLOR.green(),
                                       self.CURSOR_COLOR.blue(), alpha), 1.4))
            painter.drawEllipse(QRectF(centre.x() - radius * 0.72,
                                       centre.y() - radius * 0.72,
                                       radius * 1.44, radius * 1.44))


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
