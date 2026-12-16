"""The voice check: three moments, NOVA's real answers, and a Try again button.

One button in Settings opens this. It asks the model the three lines he keeps
hitting, through the same prompt a real turn gets, and shows his line and the reply
side by side. Nothing is graded by another model, and nothing goes into his chat
history: the answers are shown and then dropped.
"""
from __future__ import annotations

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from app.core import voice_check


class VoiceCheckWorker(QThread):
    """Asks the three moments off the UI thread, one at a time."""

    result = Signal(object)          # VoiceCheckResult
    finished_all = Signal(object)    # list of VoiceCheckResult

    def __init__(self, prompt_builder, ask, parent=None):
        super().__init__(parent)
        self.prompt_builder = prompt_builder
        self.ask = ask

    def run(self):
        results = []
        for key, label, line in voice_check.MOMENTS:
            outcome = voice_check.VoiceCheckResult(key=key, label=label, line=line)
            try:
                prompt = self.prompt_builder(line)
                reply = self.ask(prompt)
                outcome.reply = " ".join(str(reply or "").split())
                outcome.flags = voice_check.check_reply(key, outcome.reply)
            except Exception as error:                         # noqa: BLE001
                outcome.error = voice_check._explain(error)
            results.append(outcome)
            self.result.emit(outcome)
        self.finished_all.emit(results)


class VoiceCheckDialog(QDialog):
    def __init__(self, prompt_builder, ask, parent=None):
        super().__init__(parent)
        self.prompt_builder = prompt_builder
        self.ask = ask
        self.worker = None
        self.results = {}
        self.setWindowTitle("Check the voice")
        self.resize(720, 560)

        layout = QVBoxLayout(self)
        intro = QLabel("The three moments you keep hitting, asked of the real model "
                       "with the real prompt. Nothing here is graded; read the answers.")
        intro.setObjectName("muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        area = QScrollArea()
        area.setWidgetResizable(True)
        body = QWidget()
        self.rows = QVBoxLayout(body)
        self.rows.setSpacing(14)
        self.labels = {}
        for key, label, line in voice_check.MOMENTS:
            block = QWidget()
            block_layout = QVBoxLayout(block)
            block_layout.setContentsMargins(0, 0, 0, 0)
            block_layout.setSpacing(3)
            heading = QLabel(label.upper())
            heading.setObjectName("heading")
            block_layout.addWidget(heading)
            you = QLabel("You: " + line)
            you.setObjectName("muted")
            you.setWordWrap(True)
            block_layout.addWidget(you)
            reply = QLabel("Not asked yet.")
            reply.setWordWrap(True)
            reply.setTextInteractionFlags(reply.textInteractionFlags())
            block_layout.addWidget(reply)
            verdict = QLabel("")
            verdict.setWordWrap(True)
            block_layout.addWidget(verdict)
            self.rows.addWidget(block)
            self.labels[key] = {"reply": reply, "verdict": verdict}
        self.rows.addStretch()
        area.setWidget(body)
        layout.addWidget(area, 1)

        controls = QHBoxLayout()
        self.run_button = QPushButton("Run the check")
        self.run_button.clicked.connect(self.start)
        controls.addWidget(self.run_button)
        self.retry_button = QPushButton("Try again")
        self.retry_button.clicked.connect(self.start)
        self.retry_button.setVisible(False)
        controls.addWidget(self.retry_button)
        controls.addStretch()
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.close)
        controls.addWidget(close_button)
        layout.addLayout(controls)

        self.footer = QLabel("")
        self.footer.setObjectName("muted")
        self.footer.setWordWrap(True)
        layout.addWidget(self.footer)

    def start(self):
        if self.worker is not None and self.worker.isRunning():
            return None
        self.results = {}
        for key, _label, _line in voice_check.MOMENTS:
            self.labels[key]["reply"].setText("Asking...")
            self.labels[key]["verdict"].setText("")
        self.footer.setText("Asking the model three times. This can take a moment on "
                            "the local brain.")
        self.run_button.setEnabled(False)
        self.retry_button.setVisible(False)
        self.worker = VoiceCheckWorker(self.prompt_builder, self.ask, self)
        self.worker.result.connect(self.show_result)
        self.worker.finished_all.connect(self.finish)
        self.worker.start()
        return True

    def show_result(self, result):
        row = self.labels.get(result.key)
        if row is None:
            return
        self.results[result.key] = result
        if result.error:
            row["reply"].setText("No answer. " + result.error)
            row["verdict"].setText("")
            return
        row["reply"].setText("NOVA: " + result.reply)
        if result.flags:
            row["verdict"].setText("Worth a look: " + "; ".join(result.flags) + ".")
            row["verdict"].setStyleSheet("color: #FBBF24;")
        else:
            row["verdict"].setText("Nothing to flag.")
            row["verdict"].setStyleSheet("color: #4ADE80;")

    def finish(self, results):
        self.run_button.setEnabled(True)
        self.retry_button.setVisible(True)
        self.footer.setText(voice_check.summary(results))
        self.worker = None
