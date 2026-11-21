from pathlib import Path

from PySide6.QtCore import Qt, QUrl, QStandardPaths
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QFrame, QTabWidget, QFileDialog, QListWidget, QProgressBar,
    QCheckBox, QTextBrowser, QMessageBox,
)

from app.file_intelligence.indexer import search_index
from app.file_intelligence.worker import FileIndexWorker
from app.file_intelligence.duplicate_worker import DuplicateWorker
from app.intelligence.providers import provider_status
from app.intelligence.worker import AIRequestWorker
import html


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("NOVA")
        self.resize(980, 680)
        self.setMinimumSize(760, 540)
        self.selected_folder = None
        self.worker = None
        self.ai_worker = None
        self.chat_history = []

        self.setStyleSheet("""
            QWidget { background: #050811; color: #EAF2FF; }
            QFrame#panel { background: #0A1221; border: 1px solid #182A45; border-radius: 18px; }
            QLabel#muted { color: #8298B8; }
            QLineEdit { background: #0D192B; border: 1px solid #213B60; border-radius: 12px; padding: 12px; color: #F2F7FF; }
            QPushButton { background: #123D78; border: 1px solid #286BC0; border-radius: 11px; padding: 10px 16px; }
            QPushButton:hover { background: #18549D; }
            QPushButton:disabled { color: #6B7B91; background: #101A29; border-color: #1B2A40; }
            QTabWidget::pane { border: 1px solid #182A45; border-radius: 14px; background: #0A1221; }
            QTabBar::tab { background: #0A1221; color: #8298B8; padding: 10px 18px; margin-right: 5px; border-radius: 8px; }
            QTabBar::tab:selected { color: #EAF2FF; background: #123D78; }
            QListWidget { background: #08111F; border: 1px solid #1B2A40; border-radius: 10px; padding: 8px; }
            QProgressBar { background: #0D192B; border: 1px solid #213B60; border-radius: 6px; height: 10px; text-align: center; }
            QProgressBar::chunk { background: #348FE8; border-radius: 5px; }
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

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_home_tab(), "Overview")
        self.tabs.addTab(self._build_chat_tab(), "Assistant")
        self.tabs.addTab(self._build_files_tab(), "File intelligence")
        outer.addWidget(self.tabs, 1)

        self.status = QLabel("NOVA foundation · local tools available")
        self.status.setObjectName("muted")
        outer.addWidget(self.status)

    def _build_home_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        panel = QFrame()
        panel.setObjectName("panel")
        content = QVBoxLayout(panel)
        content.setAlignment(Qt.AlignmentFlag.AlignCenter)
        welcome = QLabel("Good to see you, Sir.")
        welcome.setFont(QFont("Segoe UI", 25, QFont.Weight.Medium))
        welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        note = QLabel("Your desktop assistant foundation is online.")
        note.setObjectName("muted")
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        detail = QLabel("Chat is available with opt-in AI providers. Voice activation and PC control are next.")
        detail.setObjectName("muted")
        detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content.addStretch()
        content.addWidget(welcome)
        content.addWidget(note)
        content.addSpacing(8)
        content.addWidget(detail)
        content.addStretch()
        layout.addWidget(panel, 1)
        return page

    def _build_chat_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        heading = QLabel("Talk to NOVA")
        heading.setFont(QFont("Segoe UI", 19, QFont.Weight.DemiBold))
        note = QLabel(
            "Claude handles coding and deeper reasoning; Gemini handles everyday prompts. "
            "AI requests are off until you explicitly enable them."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(note)

        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(False)
        self.chat_view.setStyleSheet(
            "QTextBrowser { background:#08111F; border:1px solid #1B2A40; "
            "border-radius:12px; padding:12px; }"
        )
        layout.addWidget(self.chat_view, 1)

        self.ai_opt_in = QCheckBox(
            "Enable AI requests for this session (provider usage may incur charges)"
        )
        self.ai_opt_in.setChecked(False)
        layout.addWidget(self.ai_opt_in)

        provider = provider_status()
        configured = []
        if provider["claude_configured"]:
            configured.append("Claude key detected")
        if provider["gemini_configured"]:
            configured.append("Gemini key detected")
        self.provider_label = QLabel(
            " · ".join(configured) if configured else
            "No provider keys detected. Add keys to a local .env file to enable AI."
        )
        self.provider_label.setObjectName("muted")
        self.provider_label.setWordWrap(True)
        layout.addWidget(self.provider_label)

        row = QHBoxLayout()
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Message NOVA...")
        self.chat_input.returnPressed.connect(self.send_chat)
        self.send_button = QPushButton("Send")
        self.send_button.clicked.connect(self.send_chat)
        row.addWidget(self.chat_input, 1)
        row.addWidget(self.send_button)
        layout.addLayout(row)
        return page

    def _append_chat(self, speaker, message):
        safe_speaker = html.escape(speaker)
        safe_message = html.escape(message).replace("\\n", "<br>")
        self.chat_view.append(
            f'<p><span style="color:#70BFFF"><b>{safe_speaker}</b></span><br>'
            f'<span style="color:#EAF2FF">{safe_message}</span></p>'
        )

    def send_chat(self):
        prompt = self.chat_input.text().strip()
        if not prompt or (self.ai_worker and self.ai_worker.isRunning()):
            return
        if not self.ai_opt_in.isChecked():
            QMessageBox.information(
                self, "AI requests are off",
                "Sir, enable AI requests for this session first. No request has been sent."
            )
            return
        status = provider_status()
        if not status["claude_configured"] and not status["gemini_configured"]:
            QMessageBox.warning(
                self, "No AI provider configured",
                "Add ANTHROPIC_API_KEY or GEMINI_API_KEY to your local .env file. "
                "NOVA has not sent anything."
            )
            return
        answer = QMessageBox.question(
            self, "Confirm AI request",
            "Send this message to NOVA's configured AI provider? "
            "Your provider may charge for API usage. Only this message and recent "
            "chat context will be sent; local files are not attached automatically.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.chat_input.clear()
        self._append_chat("Sir", prompt)
        self.chat_history.append({"role": "user", "content": prompt})
        self.send_button.setEnabled(False)
        self.chat_input.setEnabled(False)
        self.status.setText("NOVA is thinking...")
        self.ai_worker = AIRequestWorker(prompt, self.chat_history[:-1], self)
        self.ai_worker.completed.connect(self.on_ai_completed)
        self.ai_worker.failed.connect(self.on_ai_failed)
        self.ai_worker.finished.connect(self.on_ai_finished)
        self.ai_worker.start()

    def on_ai_completed(self, provider, answer):
        self._append_chat("NOVA · " + provider.title(), answer or "(No text response)")
        self.chat_history.append({"role": "assistant", "content": answer})
        self.chat_history = self.chat_history[-12:]
        self.status.setText("Ready · last response from " + provider.title())

    def on_ai_failed(self, message):
        self._append_chat("NOVA", "I couldn't complete that request: " + message)
        self.status.setText("AI request failed")

    def on_ai_finished(self):
        self.send_button.setEnabled(True)
        self.chat_input.setEnabled(True)
        self.chat_input.setFocus()
        self.ai_worker = None

    def _build_files_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        heading = QLabel("Search your files")
        heading.setFont(QFont("Segoe UI", 19, QFont.Weight.DemiBold))
        description = QLabel(
            "Build a private, local index of a folder. TXT/MD/CSV/LOG work by default; "
            "PDF/DOCX/PPTX/XLSX need the optional parser package. Nothing is uploaded."
        )
        description.setObjectName("muted")
        description.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(description)

        folder_row = QHBoxLayout()
        self.folder_label = QLabel("No folder selected")
        self.folder_label.setObjectName("muted")
        self.folder_label.setWordWrap(True)
        choose = QPushButton("Choose folder")
        choose.clicked.connect(self.choose_folder)
        folder_row.addWidget(self.folder_label, 1)
        folder_row.addWidget(choose)
        layout.addLayout(folder_row)

        actions = QHBoxLayout()
        self.index_button = QPushButton("Index folder")
        self.index_button.clicked.connect(self.start_indexing)
        self.duplicate_button = QPushButton("Find duplicates")
        self.duplicate_button.clicked.connect(self.start_duplicate_scan)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_indexing)
        actions.addWidget(self.index_button)
        actions.addWidget(self.duplicate_button)
        actions.addWidget(self.stop_button)
        actions.addStretch()
        layout.addLayout(actions)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.index_status = QLabel("Indexing has not started.")
        self.index_status.setObjectName("muted")
        layout.addWidget(self.index_status)

        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search file names and document text...")
        self.search_input.returnPressed.connect(self.search_files)
        search_button = QPushButton("Search")
        search_button.clicked.connect(self.search_files)
        search_row.addWidget(self.search_input, 1)
        search_row.addWidget(search_button)
        layout.addLayout(search_row)

        self.results = QListWidget()
        self.results.itemDoubleClicked.connect(self.open_result)
        layout.addWidget(self.results, 1)
        hint = QLabel("Tip: double-click a result to open it. Indexing may take time on large folders.")
        hint.setObjectName("muted")
        layout.addWidget(hint)
        return page

    def _database_path(self):
        base = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
        path = Path(base) / "file-index.sqlite3"
        path.parent.mkdir(parents=True, exist_ok=True)
        return str(path)

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder to index")
        if folder:
            self.selected_folder = folder
            self.folder_label.setText(folder)
            self.index_status.setText("Ready to index. Existing unchanged files will be skipped.")

    def start_indexing(self):
        if not self.selected_folder or (self.worker and self.worker.isRunning()):
            return
        self.index_button.setEnabled(False)
        self.duplicate_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.progress.show()
        self.index_status.setText("Scanning files incrementally. You can stop between files.")
        self.worker = FileIndexWorker(self.selected_folder, self._database_path(), self)
        self.worker.progress.connect(self.on_index_progress)
        self.worker.completed.connect(self.on_index_completed)
        self.worker.failed.connect(self.on_index_failed)
        self.worker.finished.connect(self.on_worker_finished)
        self.worker.start()

    def start_duplicate_scan(self):
        if not self.selected_folder or (self.worker and self.worker.isRunning()):
            return
        self.index_button.setEnabled(False)
        self.duplicate_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.progress.show()
        self.index_status.setText("Checking file sizes, then hashing matching-size files...")
        self.worker = DuplicateWorker(self.selected_folder, self)
        self.worker.completed.connect(self.on_duplicates_completed)
        self.worker.failed.connect(self.on_index_failed)
        self.worker.finished.connect(self.on_worker_finished)
        self.worker.start()

    def on_duplicates_completed(self, groups):
        self.results.clear()
        for number, (file_hash, paths) in enumerate(groups.items(), start=1):
            self.results.addItem(
                f"Duplicate set {number} · {len(paths)} files · SHA-256 {file_hash[:12]}"
            )
            header = self.results.item(self.results.count() - 1)
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            for path in paths:
                from PySide6.QtWidgets import QListWidgetItem
                item = QListWidgetItem("    " + path)
                item.setData(Qt.ItemDataRole.UserRole, path)
                self.results.addItem(item)
        self.index_status.setText(
            f"Duplicate scan complete · {len(groups)} duplicate group(s) found."
        )

    def stop_indexing(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.stop_button.setEnabled(False)
            self.index_status.setText("Stopping after the current file...")

    def on_index_progress(self, filename, indexed, skipped):
        self.index_status.setText(
            f"Processed: {filename} · indexed {indexed} · unchanged {skipped}"
        )

    def on_index_completed(self, result):
        self.index_status.setText(
            f"Index complete · {result['indexed']} updated · "
            f"{result['skipped']} unchanged · {result['errors']} errors"
        )
        self.status.setText("Local file index ready")

    def on_index_failed(self, message):
        self.index_status.setText("Indexing error: " + message)

    def on_worker_finished(self):
        self.index_button.setEnabled(True)
        self.duplicate_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.progress.hide()
        self.worker = None

    def search_files(self):
        query = self.search_input.text().strip()
        if not query:
            return
        try:
            matches = search_index(self._database_path(), query)
        except Exception as error:
            self.index_status.setText("Search error: " + str(error))
            return
        self.results.clear()
        for match in matches:
            item_text = f"{match['name']}  ·  {match['path']}"
            self.results.addItem(item_text)
            self.results.item(self.results.count() - 1).setData(
                Qt.ItemDataRole.UserRole, match["path"]
            )
        self.index_status.setText(f"{len(matches)} matching file(s) found.")

    def open_result(self, item):
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(path)
            )

    def stop_background_tasks(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait()
        if self.ai_worker and self.ai_worker.isRunning():
            self.ai_worker.wait()

    def show_and_raise(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        event.ignore()
        self.hide()
