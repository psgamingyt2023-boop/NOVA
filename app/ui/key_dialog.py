"""The one box where the Groq key goes in, with the paste built in.

The path he asked for: press the button on the welcome screen, the Groq page opens,
he copies the key there, and one press here fills the box. No second trip to the
clipboard menu, and nothing to type by hand.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QVBoxLayout)


def clipboard_key(prefix="gsk_"):
    """A key already on the clipboard, or an empty string. Only key-shaped text."""
    try:
        text = str(QApplication.clipboard().text() or "").strip()
    except Exception:                                          # noqa: BLE001
        return ""
    if text.startswith(prefix) and 30 <= len(text) <= 200 and " " not in text:
        return text
    return ""


class GroqKeyDialog(QDialog):
    """One field, one Paste button, and a plain sentence about what happens next."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Connect Groq")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        blurb = QLabel(
            "Create a free key at console.groq.com/keys and copy it. Then press Paste. "
            "NOVA keeps it in the Windows credential vault, never in its settings or "
            "files, and never in a log. Groq sets the free limits.")
        blurb.setWordWrap(True)
        layout.addWidget(blurb)

        row = QHBoxLayout()
        self.field = QLineEdit()
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.field.setPlaceholderText("gsk_...")
        self.field.setMinimumHeight(34)
        row.addWidget(self.field, 1)
        self.paste_button = QPushButton("Paste")
        self.paste_button.setMinimumHeight(34)
        self.paste_button.setToolTip("Fill the box from what you copied on the Groq page")
        self.paste_button.clicked.connect(self.paste_from_clipboard)
        row.addWidget(self.paste_button)
        layout.addLayout(row)

        self.note = QLabel("")
        self.note.setStyleSheet("color: #9FB6D0;")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        # A key already on the clipboard fills itself, so even the Paste press is
        # optional for the usual case.
        ready = clipboard_key()
        if ready:
            self.field.setText(ready)
            self.note.setText("A key was already on the clipboard, so it is in the box.")

    def paste_from_clipboard(self):
        ready = clipboard_key()
        if ready:
            self.field.setText(ready)
            self.note.setText("Pasted. Press OK and NOVA will check it with one real call.")
            return True
        self.note.setText(
            "Nothing that looks like a Groq key is on the clipboard. Copy the key on the "
            "Groq page first: it starts with gsk_.")
        return False

    def key(self):
        return self.field.text().strip()
