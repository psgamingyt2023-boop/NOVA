from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QFrame

class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("NOVA")
        self.resize(980, 680)
        self.setMinimumSize(760, 540)
        self.setStyleSheet("""
            QWidget { background: #050811; color: #EAF2FF; }
            QFrame#panel { background: #0A1221; border: 1px solid #182A45; border-radius: 18px; }
            QLabel#muted { color: #8298B8; }
            QLineEdit { background: #0D192B; border: 1px solid #213B60; border-radius: 13px; padding: 14px; color: #F2F7FF; }
            QPushButton { background: #123D78; border: 1px solid #286BC0; border-radius: 12px; padding: 12px 18px; }
            QPushButton:hover { background: #18549D; }
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 24)
        header = QHBoxLayout()
        title = QLabel("N O V A")
        title.setFont(QFont("Segoe UI", 22, QFont.Weight.DemiBold))
        sub = QLabel("YOUR DESKTOP AI COMPANION")
        sub.setObjectName("muted")
        header.addWidget(title)
        header.addStretch()
        header.addWidget(sub)
        outer.addLayout(header)
        panel = QFrame()
        panel.setObjectName("panel")
        layout = QVBoxLayout(panel)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        welcome = QLabel("Good to see you, Sir.")
        welcome.setFont(QFont("Segoe UI", 25, QFont.Weight.Medium))
        welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        note = QLabel("NOVA foundation is ready. Voice and AI integrations are next.")
        note.setObjectName("muted")
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addStretch()
        layout.addWidget(welcome)
        layout.addWidget(note)
        layout.addStretch()
        outer.addWidget(panel, 1)
        bottom = QHBoxLayout()
        self.prompt = QLineEdit()
        self.prompt.setPlaceholderText("Tell NOVA what you need...")
        send = QPushButton("Send")
        send.clicked.connect(lambda: self.status.setText("AI engine is not connected yet."))
        bottom.addWidget(self.prompt, 1)
        bottom.addWidget(send)
        outer.addLayout(bottom)
        self.status = QLabel("Foundation build · AI connection not configured")
        self.status.setObjectName("muted")
        outer.addWidget(self.status)

    def show_and_raise(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        event.ignore()
        self.hide()
