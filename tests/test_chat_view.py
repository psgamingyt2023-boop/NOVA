"""The conversation is bubbles now: order, streaming, thinking, and clearing.

These tests prove the parts a person would notice if they broke: messages stay in
the order they were said, a streamed answer grows inside one bubble instead of
making a new one per word, the thinking bubble goes away when the answer starts,
and clearing empties everything.

They cannot prove how it looks or how the motion feels; that is judged from the
rendered frames, not from a test.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.ui.chat_view import ChatView


def _view():
    QApplication.instance() or QApplication([])
    view = ChatView()
    view.resize(700, 500)
    view.show()
    QApplication.processEvents()
    return view


def test_messages_keep_the_order_they_were_said():
    view = _view()
    try:
        view.append("Sir", "first")
        view.append("NOVA", "second")
        view.append("Sir", "third")
        assert view.toPlainText() == "Sir\nfirst\nNOVA\nsecond\nSir\nthird"
    finally:
        view.close()


def test_a_streamed_answer_grows_in_one_bubble():
    view = _view()
    try:
        view.begin_stream("NOVA")
        for piece in ("Hello", " there", ", sir."):
            view.stream(piece)
        view.end_stream()
        assert len(view.bubbles()) == 1
        assert view.bubbles()[0].text() == "Hello there, sir."
    finally:
        view.close()


def test_the_thinking_bubble_is_removed_when_the_answer_starts():
    view = _view()
    try:
        view.show_thinking()
        assert len(view.bubbles()) == 1
        view.begin_stream("NOVA")
        assert len(view.bubbles()) == 1
        assert view.bubbles()[0].text() == ""
    finally:
        view.close()


def test_clearing_leaves_nothing_behind():
    view = _view()
    try:
        view.append("Sir", "hello")
        view.show_thinking()
        view.clear()
        assert view.bubbles() == []
        assert view.toPlainText() == ""
    finally:
        view.close()


def test_his_messages_and_novas_are_different_bubbles():
    view = _view()
    try:
        view.append("Sir", "mine")
        view.append("NOVA", "theirs")
        mine, theirs = view.bubbles()
        assert mine.mine is True
        assert theirs.mine is False
        assert mine.objectName() != theirs.objectName()
    finally:
        view.close()


def test_a_placeholder_shows_only_when_there_is_nothing_to_read():
    view = _view()
    try:
        view.setPlaceholderText("Ask me anything")
        assert view._placeholder.isVisible()
        view.append("Sir", "hello")
        assert not view._placeholder.isVisible()
    finally:
        view.close()


def test_a_bubble_is_never_narrower_than_its_words():
    """The clipped-bubble bug: a label given a minimum width wider than its frame
    draws straight through the rounded edge. The frame has to carry the width."""
    view = _view()
    try:
        bubble = view.append("NOVA", "Opening Chrome.")
        needed = bubble.body.fontMetrics().horizontalAdvance("Opening Chrome.")
        assert bubble.width() >= needed + 12
        long = view.append("NOVA", "word " * 200)
        assert long.width() <= int(max(view.viewport().width(), view.width(), 400) * 0.78) + 2
    finally:
        view.close()


def test_bubbles_refit_when_the_window_gets_narrower():
    """A bubble sized for a wide window must come down when the column narrows,
    or it hangs past the edge and clips. One that already fits stays put."""
    view = _view()
    try:
        bubble = view.append("NOVA", "word " * 60)
        wide = bubble.width()
        view.resize(620, 400)
        QApplication.processEvents()
        limit = int(max(view.viewport().width(), view.width(), 400) * 0.78)
        assert bubble.width() <= limit + 2
        assert bubble.width() < wide
    finally:
        view.close()
