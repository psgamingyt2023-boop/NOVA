"""The half of what he says that needs no key at all.

Without a key, anything that was not a file task ended in "no AI key is set up". What time
it is, open youtube, volume up, lock the screen, take a screenshot are not questions for a
model, and they now happen here instantly and offline - and nothing else is captured.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NOVA_SKIP_DEFERRED_STARTUP", "1")

from app.platform.quick_actions import SITES, parse_quick_action, time_answer


def test_the_clock_is_answered_locally():
    assert parse_quick_action("what time is it") == ("time", None)
    assert parse_quick_action("what's the time?") == ("time", None)
    assert parse_quick_action("kitne baje hain") == ("time", None)
    assert parse_quick_action("what is today's date") == ("time", None)
    said = time_answer()
    assert ":" in said and "," in said


def test_a_site_opens_only_from_the_known_list():
    assert parse_quick_action("open youtube") == ("site", SITES["youtube"])
    assert parse_quick_action("open whatsapp") == ("site", SITES["whatsapp"])
    # A site that is not on the list is left to the rest of NOVA, never guessed.
    assert parse_quick_action("open some-random-site.com") is None


def test_volume_lock_and_screenshot_are_recognised():
    assert parse_quick_action("volume up") == ("volume", "up")
    assert parse_quick_action("awaaz kam karo") == ("volume", "down")
    assert parse_quick_action("mute") == ("volume", "mute")
    assert parse_quick_action("lock the pc") == ("lock", None)
    assert parse_quick_action("take a screenshot") == ("screenshot", None)


def test_an_ordinary_question_is_not_a_quick_action():
    for phrase in ("what is the weather in delhi", "open google chrome",
                   "how do i lock a row in excel", "tell me a joke", ""):
        assert parse_quick_action(phrase) is None, phrase


def test_the_window_answers_the_clock_without_asking_a_model():
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication

    from app.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    QStandardPaths.setTestModeEnabled(True)
    window = MainWindow()
    spoken = []
    window.speak = spoken.append
    window._save_chat = lambda: None
    window.chat_history = []
    window.chat_view.clear()
    window.speak_replies.setChecked(True)
    try:
        window.chat_input.setText("what time is it")
        window.send_chat()
        app.processEvents()
        assert window.ai_worker is None
        assert "It is " in window.chat_view.toPlainText()
        assert spoken and spoken[-1].startswith("It is ")
    finally:
        window.close()
        app.processEvents()


def test_a_volume_command_uses_the_media_keys_and_says_so(monkeypatch):
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication

    from app.platform import quick_actions
    from app.ui.main_window import MainWindow

    pressed = []
    monkeypatch.setattr(quick_actions, "press_volume", lambda how: pressed.append(how) or "Louder, sir.")

    app = QApplication.instance() or QApplication([])
    QStandardPaths.setTestModeEnabled(True)
    window = MainWindow()
    window.speak = lambda text: None
    window._save_chat = lambda: None
    try:
        window.on_voice_command("volume up")
        app.processEvents()
        assert pressed == ["up"]
        assert "Louder, sir." in window.chat_view.toPlainText()
    finally:
        window.close()
        app.processEvents()
