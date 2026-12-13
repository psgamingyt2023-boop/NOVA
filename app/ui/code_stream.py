"""The live code view for Code Studio.

Everything in these panes comes from the run that is happening: the harness hands
over each fragment the model streams, this module decodes the code it carries and
appends it to the editor, the diff pane shows the unified diff of an edit that
actually landed on disk, and the command pane shows what a command actually
printed. Nothing is replayed, paced or padded. A slow model looks slow, and a
stopped run stops mid-line.

Why a decoder and not the raw stream: with native tool calling the code is not in
the assistant text, it is inside the JSON arguments of a tool call, arriving one
fragment at a time. `CodeFragmentDecoder` turns that fragment stream back into the
characters it encodes, so the pane shows the file being written rather than JSON.
"""
from __future__ import annotations

import re
from typing import Optional

from PySide6.QtCore import QRegularExpression, Qt
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QSyntaxHighlighter, QTextCharFormat, QTextCursor,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QListWidget, QPlainTextEdit, QSplitter, QVBoxLayout, QWidget,
)

from app.coding.stream_decode import CodeFragmentDecoder


class CodeHighlighter(QSyntaxHighlighter):
    """Keyword, string, comment and number colouring that follows the live text."""

    KEYWORDS = (
        "def", "class", "return", "import", "from", "as", "if", "elif", "else",
        "for", "while", "try", "except", "finally", "with", "lambda", "yield",
        "raise", "pass", "break", "continue", "global", "nonlocal", "assert",
        "async", "await", "None", "True", "False", "and", "or", "not", "in", "is",
        "const", "let", "var", "function", "export", "default", "new", "this",
        "typeof", "instanceof", "switch", "case", "throw", "catch", "null",
        "undefined", "true", "false", "interface", "type", "extends", "implements",
    )

    def __init__(self, document: QTextDocument):
        super().__init__(document)
        keyword_format = QTextCharFormat()
        keyword_format.setForeground(QColor("#7FC4FF"))
        keyword_format.setFontWeight(QFont.Weight.DemiBold)
        string_format = QTextCharFormat()
        string_format.setForeground(QColor("#8FE388"))
        comment_format = QTextCharFormat()
        comment_format.setForeground(QColor("#6B7A90"))
        comment_format.setFontItalic(True)
        number_format = QTextCharFormat()
        number_format.setForeground(QColor("#F2B76A"))
        definition_format = QTextCharFormat()
        definition_format.setForeground(QColor("#D6A6FF"))

        words = "|".join(re.escape(word) for word in self.KEYWORDS)
        self.rules = [
            (QRegularExpression(r"\b(?:%s)\b" % words), keyword_format),
            (QRegularExpression(r"\b(?:def|class|function)\s+([A-Za-z_][A-Za-z0-9_]*)"),
             definition_format),
            (QRegularExpression(r'"[^"\\]*(?:\\.[^"\\]*)*"'), string_format),
            (QRegularExpression(r"'[^'\\]*(?:\\.[^'\\]*)*'"), string_format),
            (QRegularExpression(r"#[^\n]*"), comment_format),
            (QRegularExpression(r"//[^\n]*"), comment_format),
            (QRegularExpression(r"\b\d+(?:\.\d+)?\b"), number_format),
        ]

    def highlightBlock(self, text: str) -> None:      # noqa: N802 (Qt name)
        for pattern, text_format in self.rules:
            match = pattern.globalMatch(text)
            while match.hasNext():
                found = match.next()
                self.setFormat(found.capturedStart(), found.capturedLength(), text_format)


class CodePane(QPlainTextEdit):
    """The editor pane: read-only, monospace, a visible caret, auto-scroll."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setFont(QFont("Consolas", 10))
        self.setCursorWidth(2)
        self.setPlaceholderText("The code appears here as the model writes it.")
        self.highlighter = CodeHighlighter(self.document())

    def append_stream(self, text: str) -> None:
        """Append a piece the model just sent, keeping the caret at the end."""
        if not text:
            return
        bar = self.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 4
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self.setTextCursor(cursor)
        if at_bottom:
            bar.setValue(bar.maximum())

    def set_text(self, text: str) -> None:
        self.setPlainText(text)
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.setTextCursor(cursor)
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    def text(self) -> str:
        return self.toPlainText()


class DiffPane(QPlainTextEdit):
    """The real unified diff of an edit that landed on disk."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setFont(QFont("Consolas", 10))
        self.setPlaceholderText("When NOVA edits a file, the change that landed shows here.")

    def show_diff(self, diff: str) -> None:
        self.setPlainText(diff or "")
        self._colour()
        bar = self.verticalScrollBar()
        bar.setValue(0)

    def _colour(self) -> None:
        added = QTextCharFormat()
        added.setForeground(QColor("#8FE388"))
        removed = QTextCharFormat()
        removed.setForeground(QColor("#FF8A8A"))
        hunk = QTextCharFormat()
        hunk.setForeground(QColor("#7FC4FF"))
        document = self.document()
        block = document.begin()
        while block.isValid():
            text = block.text()
            text_format = None
            if text.startswith("+++") or text.startswith("---"):
                text_format = hunk
            elif text.startswith("+"):
                text_format = added
            elif text.startswith("-"):
                text_format = removed
            elif text.startswith("@@"):
                text_format = hunk
            if text_format is not None:
                cursor = QTextCursor(block)
                cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
                cursor.mergeCharFormat(text_format)
            block = block.next()


class CodeStreamView(QWidget):
    """Editor, diff, activity feed and command output as one live workspace."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        header = QHBoxLayout()
        self.file_label = QLabel("No file yet")
        self.file_label.setObjectName("muted")
        self.status_label = QLabel("Idle · the view fills while NOVA works")
        self.status_label.setObjectName("muted")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        header.addWidget(self.file_label, 1)
        header.addWidget(self.status_label)
        layout.addLayout(header)

        self.editor = CodePane()
        self.diff = DiffPane()

        top = QSplitter(Qt.Orientation.Horizontal)
        top.addWidget(self.editor)
        top.addWidget(self.diff)
        top.setSizes([620, 380])

        self.activity = QListWidget()
        self.activity.setMaximumHeight(120)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setMaximumHeight(120)
        self.output.setFont(QFont("Consolas", 9))
        self.output.setPlaceholderText("Command output appears here as it runs.")

        bottom = QSplitter(Qt.Orientation.Horizontal)
        bottom.addWidget(self.activity)
        bottom.addWidget(self.output)
        bottom.setSizes([520, 480])

        # The plan is read before anything changes, so it gets its own pane
        # instead of scrolling away in the activity list.
        self.plan_box = QPlainTextEdit()
        self.plan_box.setReadOnly(True)
        self.plan_box.setMaximumHeight(130)
        self.plan_box.setFont(QFont("Consolas", 9))
        self.plan_box.setPlaceholderText(
            "The plan appears here before anything changes: files, why, and what the "
            "tests should say afterwards."
        )

        vertical = QSplitter(Qt.Orientation.Vertical)
        vertical.addWidget(top)
        vertical.addWidget(self.plan_box)
        vertical.addWidget(bottom)
        vertical.setSizes([380, 130, 170])
        layout.addWidget(vertical, 1)

        self._stream_path = ""

    # -- header ------------------------------------------------------------
    def _set_status(self, text: str) -> None:
        """One line, elided to the space the header has, full text in the tooltip."""
        clean = " ".join(str(text or "").split())
        width = int(self.width() * 0.55) or 460
        metrics = QFontMetrics(self.status_label.font())
        self.status_label.setText(metrics.elidedText(clean, Qt.TextElideMode.ElideRight, width))
        self.status_label.setToolTip(clean)

    # -- live stream -------------------------------------------------------
    def reset(self, task: str = "") -> None:
        self.editor.clear()
        self.diff.clear()
        self.output.clear()
        self.activity.clear()
        self._stream_path = ""
        self.file_label.setText("No file yet")
        self._set_status("Running · streaming the model as it answers")
        if task:
            self.add_activity("Task · " + task[:200])

    def append_code(self, text: str) -> None:
        """A piece of the file the model is writing right now."""
        self.editor.append_stream(text)

    def append_reply(self, text: str) -> None:
        """Assistant prose, shown as it arrives rather than after the fact."""
        text = (text or "").strip()
        if text:
            self._set_status("NOVA · " + text)

    def stream_file(self, path: str) -> None:
        if not path or path == self._stream_path:
            return
        self._stream_path = path
        self.file_label.setText(path)
        self.editor.clear()
        self.add_activity("Writing · " + path)

    # -- what actually landed ---------------------------------------------
    def land_edit(self, path: str, action: str, diff: str, content: str,
                  added: int = 0, removed: int = 0) -> None:
        self.file_label.setText(path)
        self._stream_path = path
        self.diff.show_diff(diff)
        verb = {"created": "Created", "updated": "Edited", "deleted": "Deleted"}.get(
            action, action or "Changed")
        self._set_status(f"{verb} {path}  (+{added}/-{removed})")
        self.add_activity(f"{verb} · {path}  (+{added}/-{removed})")
        if content and self.editor.text().strip() != content.strip():
            # The stream and the file disagree (a re-issued edit, a truncated
            # tool call). The file on disk is the truth, so show that.
            self.editor.set_text(content)

    def add_activity(self, text: str) -> None:
        line = (text or "").strip()
        if not line:
            return
        self.activity.addItem(line[:300])
        self.activity.scrollToBottom()

    def show_plan(self, text: str) -> None:
        self.plan_box.setPlainText(str(text or "").strip())
        self._set_status("Plan ready · read it before the first edit")
        self.add_activity("Plan shown")

    def show_review(self, text: str) -> None:
        body = str(text or "").strip()
        if not body:
            return
        self.plan_box.appendPlainText("\n" + body)
        self._set_status("Self-review · " + body.splitlines()[0][:120])
        self.add_activity(body.splitlines()[0][:300])

    def add_output(self, text: str) -> None:
        if not text:
            return
        self.output.appendPlainText(text.rstrip())
        bar = self.output.verticalScrollBar()
        bar.setValue(bar.maximum())

    def finish(self, status: str) -> None:
        self._set_status(status)
        self.add_activity("Finished · " + status)

    def stop(self) -> None:
        self._set_status("Stopped by you · nothing more is streamed")
        self.add_activity("Stopped by the user")


__all__ = ["CodeFragmentDecoder", "CodeHighlighter", "CodePane", "DiffPane", "CodeStreamView"]
