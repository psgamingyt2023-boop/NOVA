"""Open any app he has, by the name he would say, with no key and no model.

Before this only seven apps by name reached the local path. Everything else - chrome,
whatsapp, spotify - fell through to a model, and with no key set up that meant nothing
happened at all. The index is the Start Menu Windows already keeps, and a name that
matches nothing still falls through rather than opening the wrong thing.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.platform.app_index import build_index, resolve_app
from app.platform.windows_actions import parse_app_command


def _index(tmp_path):
    menu = tmp_path / "Start Menu" / "Programs"
    (menu / "Google Chrome").mkdir(parents=True)
    for name in ("Google Chrome", "WhatsApp", "Spotify", "Visual Studio Code",
                 "WordPad", "Uninstall Google Chrome"):
        (menu / (name + ".lnk")).write_text("", encoding="utf-8")
    return build_index([menu])


def test_he_says_the_short_name_and_gets_the_app(tmp_path):
    index = _index(tmp_path)
    assert resolve_app("chrome", index).endswith("Google Chrome.lnk")
    assert resolve_app("google chrome", index).endswith("Google Chrome.lnk")
    assert resolve_app("whatsapp", index).endswith("WhatsApp.lnk")
    assert resolve_app("code", index).endswith("Visual Studio Code.lnk")


def test_an_uninstaller_is_never_the_match(tmp_path):
    index = _index(tmp_path)
    assert "Uninstall" not in resolve_app("chrome", index)
    assert resolve_app("uninstall google chrome", index) is None


def test_a_name_that_matches_nothing_returns_nothing(tmp_path):
    index = _index(tmp_path)
    # "word" must not open WordPad: opening the wrong program is worse than asking.
    assert resolve_app("word", index) is None
    assert resolve_app("some app i do not have", index) is None
    assert resolve_app("", index) is None


def test_the_phrasing_is_read_and_ordinary_sentences_are_left_alone():
    assert parse_app_command("open chrome") == "chrome"
    assert parse_app_command("Please open Google Chrome.") == "Google Chrome"
    assert parse_app_command("launch spotify") == "spotify"
    # Not a command to open anything: this must reach the model as a sentence.
    assert parse_app_command("open question about the invoice") == "question about the invoice"
    assert parse_app_command("what is the weather") is None


def test_a_voice_command_opens_the_app_and_says_so(tmp_path, monkeypatch):
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication

    from app.ui.main_window import MainWindow

    index = _index(tmp_path)
    monkeypatch.setattr("app.platform.app_index.build_index", lambda roots=None: index)
    opened = []
    # The launcher only runs on Windows; this test drives it from a Linux box.
    monkeypatch.setattr("app.platform.windows_actions.sys.platform", "win32")
    monkeypatch.setattr("app.platform.windows_actions.os.startfile",
                        lambda path: opened.append(path), raising=False)

    app = QApplication.instance() or QApplication([])
    QStandardPaths.setTestModeEnabled(True)
    window = MainWindow()
    spoken = []
    window.speak = spoken.append
    window._save_chat = lambda: None
    # Its own record of what was done, so a later test does not read this as the last
    # thing that happened on this machine.
    import tempfile
    from pathlib import Path as _Path

    from app.core.conversation import ConversationStore

    window.conversation = ConversationStore(
        _Path(tempfile.mkdtemp(prefix="nova-open-")) / "conversation.sqlite3")
    window.chat_history = []
    window.chat_view.clear()
    try:
        window.on_voice_command("open chrome")
        app.processEvents()
        assert opened and opened[0].endswith("Google Chrome.lnk")
        assert "Opening Chrome." in window.chat_view.toPlainText()
        assert spoken and spoken[-1] == "Opening Chrome."
    finally:
        window.close()
        app.processEvents()


def test_the_start_menu_is_read_once_and_kept_for_a_minute(tmp_path, monkeypatch):
    from app.platform import app_index

    app_index.forget_index()
    reads = []

    def fake_build(roots=None):
        reads.append(1)
        return {"notepad": "C:/menu/Notepad.lnk"}

    monkeypatch.setattr(app_index, "build_index", fake_build)
    assert app_index.resolve_app("notepad") == "C:/menu/Notepad.lnk"
    assert app_index.resolve_app("notepad") == "C:/menu/Notepad.lnk"
    assert len(reads) == 1                      # walked once, not twice

    # After the minute is up it looks again, because he may have installed something.
    import time as _time

    app_index.cached_index(now=_time.time() + 120)
    assert len(reads) == 2
