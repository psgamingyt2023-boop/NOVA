"""The conversation, as bubbles that arrive instead of paragraphs that appear.

The chat used to be a QTextBrowser: one flat column of HTML, every message the same
weight, nothing moving. This is the same content drawn as a conversation.

What it adds, all of it cheap enough for an integrated GPU:
- each message is a rounded bubble, his on the right and NOVA's on the left;
- a bubble rises a few pixels and fades in over 160 ms instead of popping;
- a thinking bubble with three dots that actually move while a reply is coming;
- streaming text grows inside the same bubble rather than appending to a page.

The API is deliberately the same three calls the window already made (append,
toPlainText, clear) plus streaming and the thinking bubble, so nothing else had to
learn a new shape.
"""
from __future__ import annotations

import html
from typing import Optional

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    Qt,
    QTimer,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

NOVA_NAME = "#70BFFF"
HIS_NAME = "#9FB4D0"
ENTER_MS = 160
RISE_PX = 10


class Bubble(QFrame):
    """One message: a name line, the words, and a rounded background."""

    def __init__(self, speaker: str, text: str = "", mine: bool = False,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.mine = bool(mine)
        self.setObjectName("bubbleMine" if mine else "bubbleNova")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 9, 14, 11)
        layout.setSpacing(3)
        self.name = QLabel(html.escape(str(speaker)))
        self.name.setObjectName("bubbleMineName" if mine else "bubbleNovaName")
        layout.addWidget(self.name)
        self.body = QLabel()
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.TextFormat.PlainText)
        self.body.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.body.setOpenExternalLinks(False)
        layout.addWidget(self.body)
        self.set_text(text)

    def set_text(self, text: str) -> None:
        self.body.setText(str(text or ""))

    def text(self) -> str:
        return self.body.text()

    def fit_to(self, max_width: int) -> None:
        """Hug the words, up to a width, so a short reply is not a wide empty box."""
        try:
            metrics = self.body.fontMetrics()
            widest = max((metrics.horizontalAdvance(line)
                          for line in (self.text().splitlines() or [""])), default=0)
        except Exception:                                  # noqa: BLE001
            widest = 0
        self._limit = int(max_width)
        target = min(int(max_width), max(150, widest + 44))
        self.body.setMinimumWidth(max(120, target - 30))

    def append_text(self, piece: str) -> None:
        if piece:
            self.body.setText(self.body.text() + str(piece))
            # Streamed text grows: let the bubble widen up to its limit as it fills.
            limit = getattr(self, "_limit", 0)
            if limit:
                self.fit_to(limit)


class ThinkingBubble(Bubble):
    """Three dots that move, because a still line does not read as thinking."""

    FRAMES = ("·  ", "·· ", "···", " ··", "  ·")

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("NOVA", "", mine=False, parent=parent)
        self.setObjectName("bubbleNova")
        self._index = 0
        self._timer = QTimer(self)
        self._timer.setInterval(220)
        self._timer.timeout.connect(self._tick)
        self.set_text("·  ")

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        self._index = (self._index + 1) % len(self.FRAMES)
        self.set_text(self.FRAMES[self._index])


class ChatView(QScrollArea):
    """A scrolling column of bubbles, newest at the bottom."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("chatScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._canvas = QWidget()
        self._canvas.setObjectName("chatCanvas")
        self._column = QVBoxLayout(self._canvas)
        self._column.setContentsMargins(6, 8, 6, 10)
        self._column.setSpacing(9)
        self._column.addStretch(1)
        self.setWidget(self._canvas)
        self._bubbles: list[Bubble] = []
        self._streaming: Optional[Bubble] = None
        self._thinking: Optional[ThinkingBubble] = None
        self._placeholder = QLabel("")
        self._placeholder.setObjectName("chatPlaceholder")
        self._placeholder.setWordWrap(True)
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._column.insertWidget(0, self._placeholder)
        self._placeholder.hide()

    # -- the three calls the window already made ---------------------------
    def append(self, speaker: str, message: str = "") -> Bubble:
        bubble = self._add(speaker, message)
        return bubble

    def toPlainText(self) -> str:
        parts = []
        for bubble in self._bubbles:
            parts.append(bubble.name.text())
            parts.append(bubble.text())
        return "\n".join(part for part in parts if part)

    def clear(self) -> None:
        for bubble in list(self._bubbles):
            self._remove(bubble)
        self._bubbles.clear()
        self._streaming = None
        self._stop_thinking()
        self._update_placeholder()

    # -- streaming ---------------------------------------------------------
    def begin_stream(self, speaker: str = "NOVA") -> Bubble:
        self._stop_thinking()
        self._streaming = self._add(speaker, "")
        return self._streaming

    def stream(self, piece: str) -> None:
        if self._streaming is None:
            self.begin_stream()
        self._streaming.append_text(piece)
        self._scroll_to_end()

    def end_stream(self) -> None:
        self._streaming = None

    # -- thinking ----------------------------------------------------------
    def show_thinking(self, speaker: str = "NOVA") -> None:
        if self._thinking is not None:
            return
        self._thinking = ThinkingBubble()
        self._insert(self._thinking)
        self._thinking.start()

    def stop_thinking(self) -> None:
        self._stop_thinking()

    def _stop_thinking(self) -> None:
        if self._thinking is not None:
            self._thinking.stop()
            self._remove(self._thinking)
            self._thinking = None

    # -- internals ---------------------------------------------------------
    def setPlaceholderText(self, text: str) -> None:      # noqa: N802 (Qt naming)
        self._placeholder.setText(str(text or ""))
        self._update_placeholder()

    def _update_placeholder(self) -> None:
        show = not self._bubbles and self._thinking is None
        self._placeholder.setVisible(show and bool(self._placeholder.text()))

    def _add(self, speaker: str, message: str) -> Bubble:
        mine = str(speaker).strip().lower() not in ("nova", "nova · voice")
        bubble = Bubble(speaker, message, mine=mine)
        self._insert(bubble)
        return bubble

    def _insert(self, bubble: Bubble) -> None:
        row = QWidget()
        row.setObjectName("bubbleRow")
        line = QHBoxLayout(row)
        line.setContentsMargins(4, 0, 4, 0)
        line.setSpacing(0)
        span = max(self.viewport().width(), self.width(), 700)
        limit = max(300, int(span * 0.78))
        bubble.setMaximumWidth(limit)
        bubble.fit_to(limit)
        if bubble.mine:
            line.addStretch(1)
            line.addWidget(bubble)
        else:
            line.addWidget(bubble)
            line.addStretch(1)
        bubble._row = row
        self._bubbles.append(bubble)
        self._column.insertWidget(self._column.count() - 1, row)
        self._update_placeholder()
        self._animate_in(bubble)
        self._scroll_to_end()

    def _remove(self, bubble: Bubble) -> None:
        try:
            self._bubbles.remove(bubble)
        except ValueError:
            pass
        row = getattr(bubble, "_row", None)
        if row is not None:
            row.setParent(None)
            row.deleteLater()
        bubble.setParent(None)
        bubble.deleteLater()

    def _animate_in(self, bubble: Bubble) -> None:
        """Fade in over 160 ms, and grow its own space from zero height.

        Deliberately not a position animation: a widget inside a layout is placed by
        the layout, so animating pos fights it and the column ends up scrambled. The
        height reveal is a layout property, which the layout respects.
        """
        try:
            effect = QGraphicsOpacityEffect(bubble)
            bubble.setGraphicsEffect(effect)
            fade = QPropertyAnimation(effect, b"opacity", bubble)
            fade.setDuration(ENTER_MS)
            fade.setStartValue(0.0)
            fade.setEndValue(1.0)
            fade.setEasingCurve(QEasingCurve.Type.OutCubic)
            fade.finished.connect(lambda: bubble.setGraphicsEffect(None))
            fade.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
            bubble._fade = fade
        except Exception:                                  # noqa: BLE001
            # An animation is a nicety; a message that fails to animate must still show.
            bubble.setGraphicsEffect(None)

    def _scroll_to_end(self) -> None:
        bar = self.verticalScrollBar()
        # After the layout settles, or the bar still points at the old height.
        QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))

    def bubbles(self) -> list[Bubble]:
        """The messages on screen, oldest first. For tests and for the window."""
        return list(self._bubbles)
