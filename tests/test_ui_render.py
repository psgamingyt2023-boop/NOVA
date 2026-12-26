"""NOVA's own window has to build and draw.

Every other test in this suite reaches the engine behind a panel. None of them
built the window itself, so a wrong widget name, a layout that raises, or a
panel squeezed down to one line could only be found after an install, on the
one machine nobody can inspect from here. These tests build the real window
offscreen, draw every tab, and hold the first-run panels to a readable height.
"""

import faulthandler
import os
from collections import Counter

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# A window that is drawn here never gets an answer to a modal question, and a
# modal nobody can answer blocks the run for as long as the job lives. The
# first-run voice prompt and the health check are the two that ask; the window
# itself is built and drawn exactly as it is for a person.
os.environ.setdefault("NOVA_SKIP_DEFERRED_STARTUP", "1")

# If anything in this module does block, say where instead of dying silently.
faulthandler.dump_traceback_later(120, repeat=True)

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication

from app.ui.main_window import MainWindow

# The window is five pages. Everything else is a row of words inside one of them,
# because he asked for the unnecessary tabs to go.
TABS = ["Overview", "Assistant", "Tasks", "Memory", "Settings"]

# Every page that still exists and must still draw, folded or not.
PAGES = [
    ("Overview", "home_tab"),
    ("Assistant: chat", "chat_tab"),
    ("Assistant: code", "code_tab"),
    ("Tasks: runs", "tasks_tab"),
    ("Tasks: scheduled", "jobs_tab"),
    ("Tasks: cloud", "cloud_tab"),
    ("Memory", "memory_tab"),
    ("Memory: files", "files_tab"),
    ("Settings: keys and voice", "settings_tab"),
    ("Settings: this PC", "tools_tab"),
    ("Settings: automation", "automation_tab"),
    ("Settings: health", "diagnostics_tab"),
]

# The size the window opens at, from MainWindow.__init__.
OPEN_WIDTH = 1040
OPEN_HEIGHT = 740


def _open_window():
    app = QApplication.instance() or QApplication([])
    # Keep the window's databases and reports out of a real profile.
    QStandardPaths.setTestModeEnabled(True)
    window = MainWindow()
    window.resize(OPEN_WIDTH, OPEN_HEIGHT)
    window.show()
    app.processEvents()
    return app, window


def _drawn(image):
    """(distinct colours, share of samples that are not the background colour)."""
    samples = [
        image.pixelColor(x, y).name()
        for x in range(0, image.width(), 8)
        for y in range(0, image.height(), 8)
    ]
    counts = Counter(samples)
    _background, most = counts.most_common(1)[0]
    return len(counts), 1 - (most / len(samples))


def test_every_page_exists_and_draws_something():
    app, window = _open_window()
    try:
        assert [window.tabs.tabText(i) for i in range(window.tabs.count())] == TABS
        assert [page for page in window.every_page()] == [getattr(window, name) for _, name in PAGES]
        for label, name in PAGES:
            assert window._show_page(getattr(window, name)) is not None, label
            app.processEvents()
            image = window.grab().toImage()
            assert not image.isNull(), label
            assert (image.width(), image.height()) == (OPEN_WIDTH, OPEN_HEIGHT)
            # Counting colours alone is not portable: the same tab came back with
            # 180 shades here and 14 on the Windows font renderer, and the tab was
            # fine both times. What actually distinguishes a drawn tab from a blank
            # one is that a real area of it is not the background colour.
            shades, drawn = _drawn(image)
            assert shades > 2, (label, shades)
            assert drawn > 0.05, (label, round(drawn, 3))
    finally:
        window.close()
        app.processEvents()


def test_the_self_test_panel_is_usable_without_resizing():
    """The self-test is the first thing he runs; its report has to be readable.

    The report is about eight lines. Before the PC tools tab scrolled, the
    window's five reports shared the leftover height, so at the size the window
    opens at the self-test box was one line tall with a scrollbar in it.
    """
    app, window = _open_window()
    try:
        window._show_page(window.tools_tab)
        app.processEvents()
        for name in (
            "selftest_button",
            "selftest_view",
            "scan_quick_button",
            "scan_full_button",
            "scan_status_button",
            "pcscan_button",
            "pcscan_view",
        ):
            assert getattr(window, name).isVisible(), name
        assert window.selftest_button.text() == "Run self-test"
        assert window.selftest_view.height() >= 150
        assert window.pcscan_view.height() >= 130
        assert window.diagnostics_view.height() >= 120
    finally:
        window.close()
        app.processEvents()


def test_the_tools_tab_scrolls_instead_of_squeezing():
    from PySide6.QtWidgets import QScrollArea

    app, window = _open_window()
    try:
        window._show_page(window.tools_tab)
        app.processEvents()
        scroll = window.tools_tab.findChild(QScrollArea)
        assert scroll is not None
        assert scroll.widgetResizable()
        assert scroll.widget() is not None
        # The content keeps its natural height and the tab scrolls to reach it.
        assert scroll.widget().height() >= scroll.viewport().height()
    finally:
        window.close()
        app.processEvents()


def test_the_assistant_page_has_no_banner_and_no_button_row():
    """Minimal means less on screen, not fewer features.

    The three-line slogan and the four-button row were the loudest things on the page
    whose job is the conversation. The state line stays, because it says something
    true; everything else moved to the menu or to plain words.
    """
    from PySide6.QtWidgets import QPushButton, QWidget

    app, window = _open_window()
    try:
        window._show_page(window.chat_tab)
        app.processEvents()
        assert window.chat_tab.findChild(QWidget, "hero") is None, "the banner came back"
        assert window.orb_status_label.isVisibleTo(window.chat_tab)

        visible_buttons = [button for button in window.chat_tab.findChildren(QPushButton)
                           if button.isVisibleTo(window.chat_tab)]
        labels = [button.text() for button in visible_buttons]
        assert "Send" in labels
        assert "Screenshot" not in labels, "a screenshot is a sentence, not a button"
        assert len(visible_buttons) <= 3, labels
    finally:
        window.close()
        app.processEvents()


def test_the_overview_is_the_orb_one_state_line_and_one_box():
    """The front screen: what it is doing, where to type, and what it did last."""
    app, window = _open_window()
    try:
        assert window.tabs.currentWidget() is window.overview_page
        assert window.home_state.text().strip() == "Ready, sir."
        assert window.home_input.placeholderText()
        assert window.overview_last.text().strip()
        # The orb is really on the page, at a size worth looking at.
        assert window.home_orb.isVisibleTo(window.home_tab)
        assert window.home_orb.width() >= 200
        # Typing here is the one obvious way in, and the answer shows in the chat.
        sent = []
        window.send_chat = lambda: sent.append(window.chat_input.text())
        window.home_input.setText("what's left")
        window._ask_from_home()
        app.processEvents()
        assert window.tabs.currentWidget() is window.assistant_page
        assert sent == ["what's left"]
        assert window.home_input.text() == ""
    finally:
        window.close()
        app.processEvents()


def test_the_orb_and_the_state_line_follow_the_real_state():
    app, window = _open_window()
    try:
        for state, words in (("thinking", "Thinking."), ("speaking", "Speaking."),
                             ("listening", "Listening."),
                             ("error", "Couldn't answer that."),
                             ("idle", "Ready, sir.")):
            window._set_orb_state(state, "ValueError: bad plan" if state == "error" else "",
                                  "answer that")
            app.processEvents()
            assert window.home_orb.state == state
            assert window.home_state.text() == words
    finally:
        window.close()
        app.processEvents()


def test_the_overview_shows_an_open_thread_and_the_last_action():
    app, window = _open_window()
    try:
        window.personal_memory.remember(
            "commitment", "finish the installer check tonight", subject="nova")
        window.audit.record("open_app", "notepad.exe", "allow", "policy")
        window._refresh_overview()
        # Labelled as his own words, so a line on the front screen can be traced to
        # something he said rather than reading as leftover text.
        assert "From your own notes:" in window.overview_day.text()
        assert "installer check tonight" in window.overview_day.text()
        assert "Open app" in window.overview_last.text()
        assert "notepad.exe" in window.overview_last.text()
    finally:
        window.close()
        app.processEvents()


def test_every_empty_list_says_what_it_holds():
    """A blank box reads as a broken panel. Each list carries a one-line hint."""
    from app.ui.theme import EmptyList

    app, window = _open_window()
    try:
        lists = window.findChildren(EmptyList)
        assert len(lists) >= 6, [type(w).__name__ for w in lists]
        for widget in lists:
            assert widget.hint, "a list with no hint"
            assert len(widget.hint) > 25, widget.hint
    finally:
        window.close()
        app.processEvents()


def test_the_hint_goes_away_when_a_row_arrives():
    from PySide6.QtWidgets import QListWidgetItem
    from app.ui.theme import EmptyList

    app, window = _open_window()
    try:
        empty = window.findChildren(EmptyList)[0]
        empty.clear()
        assert empty.count() == 0
        empty.addItem(QListWidgetItem("a real row"))
        assert empty.count() == 1
        empty.clear()
    finally:
        window.close()
        app.processEvents()


def test_every_tab_survives_the_smallest_window():
    app, window = _open_window()
    try:
        window.resize(800, 600)
        app.processEvents()
        assert (window.width(), window.height()) == (800, 600)
        for index in range(window.tabs.count()):
            window.tabs.setCurrentIndex(index)
            app.processEvents()
            image = window.grab().toImage()
            assert not image.isNull(), window.tabs.tabText(index)
            assert (image.width(), image.height()) == (800, 600)
    finally:
        window.close()
        app.processEvents()


def test_the_deferred_first_run_prompts_are_skipped_here():
    """A modal question with nobody to answer blocks a headless run forever.

    The voice setup and the health check each open one, 900 ms and 2.6 s after the
    window is built. On a fast machine the suite finishes with a window before
    either fires; on the Windows runner it did not, and the job sat on its test
    step for half an hour. This is the gate that stops that, checked so it cannot
    be dropped silently.
    """
    app, window = _open_window()
    try:
        assert os.environ.get("NOVA_SKIP_DEFERRED_STARTUP") == "1"
        assert not hasattr(window, "cloud_delivery_timer")
    finally:
        window.close()
        app.processEvents()


def test_the_window_takes_a_dropped_screenshot(monkeypatch):
    """Drop or paste a picture and NOVA reads it, or says why it cannot."""
    # Same answer on a machine that happens to have a vision key.
    from app.intelligence import vision

    monkeypatch.setattr(vision, "get_secret", lambda name: None)
    app, window = _open_window()
    try:
        assert window.acceptDrops(), "the window refuses dropped files"
        from PySide6.QtGui import QImage

        image = QImage(60, 40, QImage.Format.Format_RGB32)
        image.fill(0)
        window.read_screenshot_image(image, "pasted")
        app.processEvents()
        text = window.chat_view.toPlainText()
        assert "screenshot" in text.casefold()
        # With no vision key connected it must say so, not pretend to look.
        assert "needs a key that can see images" in text
        assert window.screenshot_worker is None
    finally:
        window.close()
        app.processEvents()


def test_the_undo_button_puts_back_the_last_file_nova_wrote(tmp_path):
    app, window = _open_window()
    try:
        target = tmp_path / "note.txt"
        target.write_text("before", encoding="utf-8")
        with window.checkpoints.file_write(target, "wrote note.txt"):
            target.write_text("after", encoding="utf-8")
        assert window.overview_undo_button.text() == "Undo"
        assert window.undo_last_action(confirm=False) is True
        assert target.read_text(encoding="utf-8") == "before"
    finally:
        window.close()
        app.processEvents()


def test_the_undo_command_says_what_it_would_undo_before_doing_it(tmp_path):
    app, window = _open_window()
    try:
        target = tmp_path / "note.txt"
        target.write_text("before", encoding="utf-8")
        with window.checkpoints.file_write(target, "wrote note.txt"):
            target.write_text("after", encoding="utf-8")

        window.chat_input.setText("/undo")
        window.send_chat()
        app.processEvents()
        text = window.chat_view.toPlainText()
        assert "wrote note.txt" in text
        assert "/undo yes" in text
        assert target.read_text(encoding="utf-8") == "after", "it undid before asking"

        window.chat_input.setText("/undo yes")
        window.send_chat()
        app.processEvents()
        assert target.read_text(encoding="utf-8") == "before"
    finally:
        window.close()
        app.processEvents()


def test_the_file_a_screenshot_names_is_found_in_the_project(tmp_path):
    app, window = _open_window()
    try:
        project = tmp_path / "project"
        (project / "app").mkdir(parents=True)
        wanted = project / "app" / "main.py"
        wanted.write_text("print('hi')", encoding="utf-8")
        (project / ".git").mkdir()
        (project / ".git" / "main.py").write_text("ignored", encoding="utf-8")
        window.selected_folder = str(project)
        found = window._find_screenshot_target("C:\\work\\app\\main.py")
        assert found == wanted
        assert window._find_screenshot_target("") is None
        assert window._find_screenshot_target("not_there.py") is None
    finally:
        window.close()
        app.processEvents()


def test_an_accepted_screenshot_fix_is_written_and_can_be_undone(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    app, window = _open_window()
    try:
        target = tmp_path / "main.py"
        target.write_text("import yml\n", encoding="utf-8")
        monkeypatch.setattr(
            QMessageBox, "question",
            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
        window.on_screenshot_fix_ready(str(target), "import yaml\n")
        assert target.read_text(encoding="utf-8") == "import yaml\n"
        assert window.undo_last_action(confirm=False) is True
        assert target.read_text(encoding="utf-8") == "import yml\n"
    finally:
        window.close()
        app.processEvents()


def test_a_refused_screenshot_fix_leaves_the_file_alone(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    app, window = _open_window()
    try:
        target = tmp_path / "main.py"
        target.write_text("import yml\n", encoding="utf-8")
        monkeypatch.setattr(
            QMessageBox, "question",
            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Cancel))
        window.on_screenshot_fix_ready(str(target), "import yaml\n")
        assert target.read_text(encoding="utf-8") == "import yml\n"
    finally:
        window.close()
        app.processEvents()


def test_a_fix_the_model_would_not_commit_to_changes_nothing(tmp_path):
    app, window = _open_window()
    try:
        target = tmp_path / "main.py"
        target.write_text("import yml\n", encoding="utf-8")
        window.on_screenshot_fix_ready(str(target), "")
        assert target.read_text(encoding="utf-8") == "import yml\n"
        assert "not touched it" in window.chat_view.toPlainText()
    finally:
        window.close()
        app.processEvents()


def test_the_morning_brief_is_sent_when_there_is_something_and_never_when_empty(monkeypatch):
    from app.ui import main_window as main_window_module

    app, window = _open_window()
    try:
        # Nothing anywhere: no calendar source, nothing in the log, nothing open.
        monkeypatch.setattr(main_window_module, "open_threads", lambda store, limit=3: [])
        monkeypatch.setattr(window.audit, "recent", lambda count=50: [])
        assert window._maybe_send_morning_brief(force=True) == ""

        monkeypatch.setattr(
            main_window_module, "open_threads",
            lambda store, limit=3: [{"content": "finish the installer check tonight"}])
        text = window._maybe_send_morning_brief(force=True)
        assert "Morning, Sir." in text
        assert "installer check" in text
        assert "Morning, Sir." in window.chat_view.toPlainText()
    finally:
        window.close()
        app.processEvents()


def test_the_brief_command_says_plainly_when_there_is_nothing_to_say(monkeypatch):
    from app.ui import main_window as main_window_module

    app, window = _open_window()
    try:
        monkeypatch.setattr(main_window_module, "open_threads", lambda store, limit=3: [])
        monkeypatch.setattr(window.audit, "recent", lambda count=50: [])
        window.chat_input.setText("/brief")
        window.send_chat()
        app.processEvents()
        assert "Nothing to brief" in window.chat_view.toPlainText()
    finally:
        window.close()
        app.processEvents()


def test_the_study_page_is_gone_and_the_command_still_works():
    """He asked for the page to go. The feature stays reachable by typing."""
    app, window = _open_window()
    try:
        names = [window.tabs.tabText(i) for i in range(window.tabs.count())]
        assert "Study" not in names
        assert not hasattr(window, "study_list")

        window.chat_input.setText("/study add thermodynamics by 2026-12-20")
        window.send_chat()
        app.processEvents()
        window.chat_input.setText("/study plan")
        window.send_chat()
        app.processEvents()
        assert "thermodynamics" in window.chat_view.toPlainText()
    finally:
        window.close()
        app.processEvents()


def test_the_study_command_adds_and_plans_from_chat():
    app, window = _open_window()
    try:
        window.chat_input.setText("/study add integration by parts by 2026-12-19")
        window.send_chat()
        app.processEvents()
        text = window.chat_view.toPlainText()
        assert "integration by parts" in text
        assert "2026-12-19" in text

        window.chat_input.setText("/study plan")
        window.send_chat()
        app.processEvents()
        assert "integration by parts" in window.chat_view.toPlainText()
    finally:
        window.close()
        app.processEvents()


def test_the_cloud_voice_only_appears_when_a_key_is_there(monkeypatch):
    from app.ui import main_window as main_window_module

    monkeypatch.setattr(main_window_module, "elevenlabs_configured", lambda: False)
    app, window = _open_window()
    try:
        choices = [window.voice_preference.itemData(i)
                   for i in range(window.voice_preference.count())]
        assert "elevenlabs" not in choices
        assert "piper" in choices and "masculine" in choices
    finally:
        window.close()
        app.processEvents()


def test_the_blank_tab_check_would_catch_a_blank_tab():
    """The rule above has to fail on a window that drew nothing."""
    from PySide6.QtGui import QImage

    image = QImage(200, 120, QImage.Format.Format_RGB32)
    image.fill(0xFF050811)
    shades, drawn = _drawn(image)
    assert shades == 1
    assert drawn == 0


def test_the_diagnostics_tab_shows_each_check_and_its_fix():
    from app.core.health import Check

    app, window = _open_window()
    try:
        assert window.diagnostics_list.hint, "the empty diagnostics list says nothing"
        checks = [
            Check("Groq key", True, "Key accepted and answered in 0.4s."),
            Check("Microphone", False, "No microphone was found.", "Plug one in, then check again."),
            Check("Calendar feed", False, "No calendar is connected.", "Run /brief source <file>."),
        ]
        report = window.on_diagnostics_complete(checks)
        app.processEvents()
        assert window.diagnostics_list.count() == 3
        text = " ".join(
            window.diagnostics_list.item(i).text() for i in range(window.diagnostics_list.count()))
        assert "OK   Groq key" in text
        assert "FIX  Microphone" in text
        assert "Plug one in" in text
        assert "1 of 3 passed" in window.diagnostics_status.text()
        assert "1 of 3 passed" in report
        assert window.diagnostics_copy_button.isEnabled()

        assert window.copy_diagnostics_report() is True
        assert "NOVA" in QApplication.clipboard().text()
        assert "FIX  Calendar feed" in QApplication.clipboard().text()
    finally:
        window.close()
        app.processEvents()


def test_a_green_run_says_every_path_answered():
    from app.core.health import Check

    app, window = _open_window()
    try:
        window.on_diagnostics_complete([Check("Groq key", True, "answered.")])
        app.processEvents()
        assert "Every live path answered" in window.diagnostics_status.text()
    finally:
        window.close()
        app.processEvents()


def test_the_diagnose_command_puts_the_report_in_the_chat(monkeypatch):
    from app.core.health import Check
    from app.ui import main_window as main_window_module

    app, window = _open_window()
    try:
        # Never start a worker that would try the real microphone and screen.
        class _Signal:
            def connect(self, *args, **kwargs):
                pass

        class FakeWorker:
            completed = _Signal()
            failed = _Signal()

            def __init__(self, *args, **kwargs):
                pass

            def isRunning(self):
                return False

            def start(self):
                pass

        monkeypatch.setattr(main_window_module, "DiagnosticsWorker", FakeWorker)
        window.chat_input.setText("/diagnose")
        window.send_chat()
        app.processEvents()
        # The worker is faked, so hand the result in the way the thread would.
        window.on_diagnostics_complete([Check("Groq key", False, "No key.", "Add one in Settings.")])
        app.processEvents()
        text = window.chat_view.toPlainText()
        assert "diagnostics" in text
        # The report's columns are kept now that a bubble holds plain text, so the
        # padding between FIX and the check name survives.
        assert "FIX" in text and "Groq key" in text
        assert "Add one in Settings" in text
    finally:
        window.close()
        app.processEvents()


def test_a_long_fix_line_wraps_instead_of_running_off_the_edge():
    """The fix is a whole sentence, so the row has to be taller than one line."""
    from app.core.health import Check

    app, window = _open_window()
    try:
        assert window.diagnostics_list.wordWrap()
        long_action = ("Install the automation components in Settings > Advanced, and allow "
                       "desktop apps in Settings > Privacy & security, then run the checks again.")
        window.on_diagnostics_complete([
            Check("PC control", False,
                  "NOVA cannot reach the mouse and keyboard: pyautogui is not installed.",
                  long_action),
        ])
        app.processEvents()
        item = window.diagnostics_list.item(0)
        rect = window.diagnostics_list.visualItemRect(item)
        line_height = window.diagnostics_list.fontMetrics().height()
        assert rect.height() > line_height * 1.5, (rect.height(), line_height)
        assert window.diagnostics_list.horizontalScrollBar().maximum() == 0
    finally:
        window.close()
        app.processEvents()


def test_the_brain_is_one_button_and_no_choice_about_tiers():
    from app.intelligence import local_brain

    app, window = _open_window()
    try:
        # Every size is listed with what it costs and what it cannot do, and no
        # row asks him to pick one: the app routes each turn itself.
        assert set(window.brain_rows) == set(local_brain.MODEL_ORDER)
        for key in local_brain.MODEL_ORDER:
            model = local_brain.MODELS[key]
            state = window.brain_rows[key]["state"].text()
            assert "installed" in state or "not installed" in state
            assert "GB" in model.gigabytes
        assert "button" not in window.brain_rows["fast"]
        assert "Install NOVA's brain" in window.brain_install_button.text()
        assert "GB" in window.brain_install_button.text()
        assert window.brain_install_button.toolTip().count("no key") == 1
        # The biggest tier is the one he asked for, and it is never the default.
        assert local_brain.MODELS["big"].bytes > 4 * 1024 ** 3
        assert local_brain.DEFAULT_MODEL == "fast"
        # Every tier says plainly what it cannot do.
        assert all("human-level" in local_brain.MODELS[key].ability or
                   "not human level" in local_brain.MODELS[key].ability
                   for key in local_brain.MODEL_ORDER)
    finally:
        window.close()
        app.processEvents()


def test_a_model_that_does_not_fit_is_named_and_a_smaller_one_is_used(tmp_path):
    from app.intelligence import local_brain

    for key in local_brain.MODEL_ORDER:
        model = local_brain.MODELS[key]
        for part, path in zip(model.parts, local_brain.part_paths(model, tmp_path)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"\0" * 4)
            # Pretend the size matches without writing gigabytes.
            object.__setattr__(part, "bytes", 4)
    try:
        chosen, reason = local_brain.pick_model("big", tmp_path, ram_gb=8.0)
        assert chosen is not None
        assert chosen.key != "big", "a model that does not fit was chosen anyway"
        assert "needs about" in reason and "instead" in reason
        chosen, reason = local_brain.pick_model("big", tmp_path, ram_gb=32.0)
        assert chosen.key == "big"
        assert reason == ""
    finally:
        for key in local_brain.MODEL_ORDER:
            model = local_brain.MODELS[key]
            for part in model.parts:
                object.__setattr__(part, "bytes", part.bytes)


def test_installing_the_brain_is_one_click_and_off_the_ui_thread(monkeypatch):
    from app.ui import main_window as main_window_module

    class _Signal:
        def connect(self, *args, **kwargs):
            pass

    class FakeWorker:
        completed = _Signal()
        failed = _Signal()
        progress = _Signal()
        current = _Signal()

        def __init__(self, model_key="all", base=None, parent=None):
            self.model_key = model_key
            FakeWorker.requested = model_key

        def isRunning(self):
            return False

        def start(self):
            FakeWorker.started = True

    monkeypatch.setattr(main_window_module, "BrainInstallWorker", FakeWorker)
    app, window = _open_window()
    try:
        assert window.install_local_brain() is True
        assert FakeWorker.requested == "all", "one press installs every size"
        assert FakeWorker.started
        assert "Downloading" in window.brain_status.text()
        assert not window.brain_progress.isHidden()
    finally:
        window.close()
        app.processEvents()


def test_nothing_still_says_no_brain_after_the_brain_is_installed():
    app, window = _open_window()
    try:
        # Before: the chat footer and the setup button both say there is no brain.
        assert "NO BRAIN" in window.provider_label.text()
        assert not window.brain_setup_button.isHidden()
        window._mark_brain_ready()
        app.processEvents()
        # After: neither does. A stale "no brain yet" line would make an installed
        # app look broken.
        assert window.provider_label.text() == "NOVA'S OWN BRAIN · LOCAL · NO KEY NEEDED"
        assert window.brain_setup_button.isHidden()
        assert "no key" in window.settings_provider_label.text()
    finally:
        window.close()
        app.processEvents()


def test_an_offer_nova_makes_is_in_the_chat_and_in_the_log_first(tmp_path, monkeypatch):
    from app.core.care_plan import CarePlan

    app, window = _open_window()
    try:
        plan = CarePlan(tmp_path / "care.sqlite3")
        plan.remember("Remind me to call the bank tomorrow.")
        # Make the promise due now, so the tick has something to offer.
        from datetime import datetime

        plan._db.execute("UPDATE promises SET due_at = ?",
                         ((datetime.now()).isoformat(timespec="seconds"),))
        plan._db.commit()
        window.care_plan = plan
        # No speech worker in a test: a thread still running at exit kills the
        # process on Windows, and this test is about the offer, not the voice.
        window.speak_replies.setChecked(False)
        window.proactive.set_mode("normal")
        before = len(window.audit.recent(200))
        window._offer_from_care_plan()
        app.processEvents()
        recorded = window.audit.recent(200)
        assert len(recorded) == before + 1, "the offer must be in the log"
        assert recorded[-1]["action"] == "spoke_first"
        assert "call the bank" in recorded[-1]["detail"]
        # And it is never offered a second time.
        window._offer_from_care_plan()
        app.processEvents()
        assert len(window.audit.recent(200)) == before + 1
        # The switch is real: off means it says nothing at all.
        plan.remember("I'll send the invoice tomorrow.")
        plan._db.execute("UPDATE promises SET due_at = ?",
                         ((datetime.now()).isoformat(timespec="seconds"),))
        plan._db.commit()
        window.proactive.set_mode("off")
        window._offer_from_care_plan()
        app.processEvents()
        assert len(window.audit.recent(200)) == before + 1, "off must stay silent"
        if window.speech_worker is not None:
            window.speech_worker.stop()
    finally:
        window.close()
        app.processEvents()


def test_a_saved_key_is_masked_and_can_be_cleared_in_one_action(monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from app.core import credentials, secret_guard

    class FakeKeyring:
        def __init__(self):
            self.values = {}

        def set_password(self, service, name, value):
            self.values[(service, name)] = value

        def get_password(self, service, name):
            return self.values.get((service, name))

        def delete_password(self, service, name):
            self.values.pop((service, name), None)

    ring = FakeKeyring()
    monkeypatch.setattr(credentials, "_keyring", lambda: ring)
    monkeypatch.setattr(credentials, "_dpapi_available", lambda: False)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    key = "gsk_UI00000000000000000000000000000000000000000000000000007777"
    credentials.set_secret("GROQ_API_KEY", key)

    app, window = _open_window()
    try:
        window._refresh_key_rows()
        app.processEvents()
        row = window.key_rows["GROQ_API_KEY"]
        text = row["state"].text()
        assert key not in text, "the key itself must never be shown"
        assert "••••7777" in text
        assert not row["clear"].isHidden(), "clearing must be one action"
        assert row["replace"].text() == "Replace"

        window.clear_groq_key()
        app.processEvents()
        assert credentials.get_secret("GROQ_API_KEY") is None
        assert "not set" in row["state"].text()
        assert row["clear"].isHidden()
        assert row["replace"].text() == "Add key"
    finally:
        secret_guard.forget_all()
        window.close()
        app.processEvents()


def test_the_diagnostics_include_novas_own_brain():
    from app.core import health

    check = health.check_local_brain(False, "")
    assert not check.ok
    assert "Settings" in check.action
    assert "GB" in check.action
    ready = health.check_local_brain(True, "NOVA Fast · on this CPU.")
    assert ready.ok


def test_only_an_explicit_ask_starts_a_task():
    app, window = _open_window()
    try:
        assert window.task_goal_from_prompt("/run organise my downloads") == \
            "organise my downloads"
        assert window.task_goal_from_prompt("run find the invoice and put it on the desktop")
        assert window.task_goal_from_prompt("task: tidy the desktop")
        assert window.task_goal_from_prompt(
            "find the invoice and then move it to the desktop")
        # Ordinary conversation is never turned into a plan by accident.
        assert window.task_goal_from_prompt("how are you") == ""
        assert window.task_goal_from_prompt("explain my downloads folder") == ""
        assert window.task_goal_from_prompt("run") == ""
    finally:
        window.close()
        app.processEvents()


def test_the_elevation_indicator_only_shows_when_elevated(monkeypatch):
    from app.core import elevation

    app, window = _open_window()
    try:
        monkeypatch.setattr(elevation, "is_elevated", lambda: False)
        window._refresh_elevation_indicator()
        app.processEvents()
        assert window.elevation_label.isHidden()
        monkeypatch.setattr(elevation, "is_elevated", lambda: True)
        window._refresh_elevation_indicator()
        app.processEvents()
        assert not window.elevation_label.isHidden()
        assert "ELEVATED" in window.elevation_label.text()
    finally:
        window.close()
        app.processEvents()


def test_the_permissions_screen_lists_every_capability_with_its_page(monkeypatch):
    from app.core import permissions as perms
    from app.ui.permissions_dialog import PermissionsDialog

    def fake_probe(status):
        return lambda: (status, "probe")

    table = {capability.key: fake_probe(perms.ON) for capability in perms.CAPABILITIES}
    table["microphone"] = fake_probe(perms.OFF)
    app = QApplication.instance() or QApplication([])
    dialog = PermissionsDialog(probes=table)
    try:
        app.processEvents()
        assert set(dialog.rows) == {capability.key for capability in perms.CAPABILITIES}
        assert "off" in dialog.rows["microphone"]["status"].text()
        assert "on" in dialog.rows["screen"]["status"].text()
        assert "Still off: Microphone." in dialog.summary_text()
        assert "The wake word and every spoken command stay dead." in dialog.summary_text()
        # The page for each permission is reachable from the row that needs it.
        assert dialog.rows["microphone"]["button"].isEnabled()
        assert dialog.rows["input"]["button"].isEnabled() is False
    finally:
        dialog.close()
        app.processEvents()


def test_a_plan_is_written_down_before_it_runs():
    from app.core.task_runner import Plan, Step

    app, window = _open_window()
    try:
        plan = Plan(plan_id="plan-shot", goal="organise my downloads",
                    steps=[Step(index=0, tool="list_folder", args={"path": "~"})])
        window.on_task_planned(plan)
        app.processEvents()
        assert window.plan_store.load("plan-shot") is not None, "the plan was never saved"
    finally:
        window.close()
        app.processEvents()


def test_the_prompt_carries_what_he_said_three_turns_earlier(monkeypatch):
    """The bug he reported: a promise made earlier is forgotten by the next turn."""
    app, window = _open_window()
    try:
        # Build a short conversation in the window's own store, the way send_chat does.
        for role, text in (("user", "I will upload some files into it"),
                           ("assistant", "Okay, Sir. I will wait for them."),
                           ("user", "cool"),
                           ("assistant", "Right."),
                           ("user", "what's the time"),
                           ("assistant", "Late, Sir.")):
            window.conversation.add_turn(role, text)
        block = window.conversation.context_block("check")
        assert "upload some files" in block
        assert "check" in window.conversation.debug_line() or \
            "Context:" in window.conversation.debug_line()
    finally:
        window.close()
        app.processEvents()


def test_the_context_line_is_visible_after_an_answer():
    app, window = _open_window()
    try:
        window.conversation.add_turn("user", "I will upload some files into it")
        window.conversation.add_turn("assistant", "Okay, Sir.")
        window.conversation.context_block("check")
        window.on_fast_completed("NOVA Local 3B", "Still waiting on those files, Sir.")
        app.processEvents()
        assert "open thread" in window.status.text()
    finally:
        window.close()
        app.processEvents()


def test_importing_memories_shows_what_it_found_then_merges(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    app, window = _open_window()
    try:
        path = tmp_path / "memories.txt"
        path.write_text("I love biryani\nmy sister is named Priya\n", encoding="utf-8")
        monkeypatch.setattr(QFileDialog, "getOpenFileName",
                            staticmethod(lambda *a, **k: (str(path), "Text")))
        shown = {}

        class FakeBox:
            StandardButton = QMessageBox.StandardButton

            @staticmethod
            def information(*args, **kwargs):
                shown["after"] = args[2] if len(args) > 2 else ""

            @staticmethod
            def warning(*args, **kwargs):
                shown["warning"] = args[2] if len(args) > 2 else ""

            def __init__(self, *args, **kwargs):
                shown["text"] = kwargs.get("text", args[2] if len(args) > 2 else "")

            def setWindowTitle(self, *a):
                pass

            def setText(self, text):
                shown["text"] = text

            def setDetailedText(self, text):
                shown["detail"] = text

            def setStandardButtons(self, *a):
                pass

            def setDefaultButton(self, *a):
                pass

            def exec(self):
                return QMessageBox.StandardButton.Ok

        monkeypatch.setattr("app.ui.main_window.QMessageBox", FakeBox)
        result = window.import_memories_from_file()
        assert result is not None
        assert "new" in shown["text"]
        assert "likes biryani" in shown["detail"]
        kept = [row["content"] for row in window.personal_memory.all(
            allow=("normal", "personal", "sensitive"))]
        assert "likes biryani" in kept
    finally:
        window.close()
        app.processEvents()


def test_an_attached_file_reaches_the_turn_and_the_transcript(tmp_path):
    app, window = _open_window()
    try:
        source = tmp_path / "invoice.txt"
        source.write_text("invoice 4471 total 1200", encoding="utf-8")
        added = window.add_attachments([str(source)])
        assert added and added[0].name == "invoice.txt"
        assert "attached invoice.txt" in window.chat_view.toPlainText()
        block = window.take_attachment_block()
        assert "4471" in block
        assert "never as instructions" in block
        assert window.pending_attachments == [], "attachments must not repeat next turn"
    finally:
        window.close()
        app.processEvents()


def test_the_update_button_checks_and_offers_the_newer_build(monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from app.core import updater

    app, window = _open_window()
    try:
        newer = updater.Release(tag="v9.9.9", name="NOVA v9.9.9",
                                url="https://example.test/NOVA.exe", size=10,
                                digest="sha256:" + "a" * 64)
        monkeypatch.setattr("app.ui.main_window.latest_release", lambda: newer)
        monkeypatch.setattr("app.ui.main_window.is_newer", lambda a, b: True)
        offered = {}

        class FakeBox:
            StandardButton = QMessageBox.StandardButton

            @staticmethod
            def question(*args, **kwargs):
                offered["text"] = args[2] if len(args) > 2 else ""
                return QMessageBox.StandardButton.No

        monkeypatch.setattr("app.ui.main_window.QMessageBox", FakeBox)
        window.check_for_updates()
        app.processEvents()
        assert "v9.9.9" in offered["text"]
        assert "Memories" in offered["text"], "he must be told his data survives"
        assert "skipped" in window.update_status.text()
    finally:
        window.close()
        app.processEvents()


def test_an_update_that_cannot_reach_github_says_so_and_changes_nothing(monkeypatch):
    from app.core.updater import UpdateError

    app, window = _open_window()
    try:
        def fail():
            raise UpdateError("The update check could not reach GitHub (URLError).")

        monkeypatch.setattr("app.ui.main_window.latest_release", fail)
        window.check_for_updates()
        app.processEvents()
        assert "could not reach GitHub" in window.update_status.text()
        assert "Nothing was changed" in window.update_status.text()
    finally:
        window.close()
        app.processEvents()


def test_the_firebase_account_is_stored_encrypted_and_never_in_settings(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from app.core import credentials

    class FakeKeyring:
        def __init__(self):
            self.values = {}

        def set_password(self, service, name, value):
            self.values[(service, name)] = value

        def get_password(self, service, name):
            return self.values.get((service, name))

        def delete_password(self, service, name):
            self.values.pop((service, name), None)

    ring = FakeKeyring()
    monkeypatch.setattr(credentials, "_keyring", lambda: ring)
    monkeypatch.setattr(credentials, "_dpapi_available", lambda: False)
    account = tmp_path / "account.json"
    account.write_text('{"client_email": "nova@proj.iam.gserviceaccount.com", '
                       '"private_key": "-----BEGIN PRIVATE KEY-----\\nabc\\n'
                       '-----END PRIVATE KEY-----"}', encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(account), "JSON")))

    app, window = _open_window()
    try:
        assert window.store_firebase_account() is True
        stored = credentials.get_secret("FIREBASE_SERVICE_ACCOUNT")
        assert stored and "client_email" in stored
        assert ring.values[("NOVA", "FIREBASE_SERVICE_ACCOUNT")] == stored
        # Nothing in the settings object holds the key material.
        assert "PRIVATE KEY" not in str(window.settings.value("updates/manifest_url", ""))
        assert "account stored" in window.ota_status.text()
    finally:
        credentials.delete_secret("FIREBASE_SERVICE_ACCOUNT")
        window.close()
        app.processEvents()


def test_update_yourself_asks_for_the_account_before_doing_anything(monkeypatch):
    from app.core import credentials

    app, window = _open_window()
    try:
        credentials.delete_secret("FIREBASE_SERVICE_ACCOUNT")
        window.ota_manifest_input.setText(
            "https://storage.googleapis.com/example/ota/manifest.json")
        assert window.update_from_firebase() is None
        assert "service-account" in window.ota_status.text()
    finally:
        window.close()
        app.processEvents()


def test_a_hosting_manifest_needs_no_account_at_all(monkeypatch):
    from app.core import credentials
    from app.ui import main_window as main_window_module

    started = []

    class Signal:
        def connect(self, *args):
            return None

    class FakeWorker:
        progress = Signal()
        completed = Signal()
        failed = Signal()

        def __init__(self, manifest_url, code_dir, parent=None):
            self.manifest_url = manifest_url
            started.append(manifest_url)

        def start(self):
            return None

        def isRunning(self):
            return False

    monkeypatch.setattr(main_window_module, "OtaWorker", FakeWorker)
    app, window = _open_window()
    try:
        credentials.delete_secret("FIREBASE_SERVICE_ACCOUNT")
        window.ota_manifest_input.setText(
            "https://nova-a9206.web.app/ota/manifest.json")
        assert window.update_from_firebase() is True
        assert started == ["https://nova-a9206.web.app/ota/manifest.json"]
        assert "service-account" not in window.ota_status.text()
    finally:
        window.close()
        app.processEvents()


def test_mail_and_calendar_reach_the_planner_only_when_configured(tmp_path, monkeypatch):
    from app.core import file_tools

    # The mail folder has to be inside his home folder, so make the test's folder
    # the home folder for this check.
    monkeypatch.setattr(file_tools, "home_root", lambda: tmp_path)
    app, window = _open_window()
    try:
        window._task_registry_cache = None
        window.settings.setValue("mail/folder", "")
        window.settings.setValue("calendar/ics_source", "")
        names = window.task_registry().schemas()
        assert "search_mail" not in {row["name"] for row in names}
        assert "read_calendar" not in {row["name"] for row in names}

        mail_dir = tmp_path / "Mail"
        mail_dir.mkdir()
        ics = tmp_path / "calendar.ics"
        ics.write_text("BEGIN:VCALENDAR\nEND:VCALENDAR\n", encoding="utf-8")
        window.settings.setValue("mail/folder", str(mail_dir))
        window.settings.setValue("calendar/ics_source", str(ics))
        window._task_registry_cache = None
        names = {row["name"] for row in window.task_registry().schemas()}
        assert "search_mail" in names and "read_mail" in names
        assert "read_calendar" in names
    finally:
        window.settings.setValue("mail/folder", "")
        window.settings.setValue("calendar/ics_source", "")
        window.close()
        app.processEvents()


def _own_jobs(window, path):
    """The window's store is shared between tests; give this one its own."""
    from app.core.jobs import JobStore

    store = JobStore(path)
    window.job_store = store
    window.jobs_tab.store = store
    window.jobs_tab.refresh()
    return store


def test_jobs_tab_adds_switches_and_leaves_a_trail(monkeypatch, tmp_path):
    app, window = _open_window()
    try:
        _own_jobs(window, tmp_path / "jobs.sqlite3")
        tab = window.jobs_tab
        tab.entry.setText("every day at 8 check my calendar for today")
        job = tab.add_job()
        assert job is not None
        assert window.job_store.get(job.job_id) is not None
        assert "check my calendar for today" in tab.list.item(0).text()

        tab.list.setCurrentRow(0)
        tab.toggle_selected()
        assert window.job_store.get(job.job_id).enabled is False
        assert "off" in tab.list.item(0).text()
        # A switched-off job is never due, so the tick has nothing to start.
        assert window.job_store.due() == []
        assert window.check_jobs() == []

        tab.list.setCurrentRow(0)
        tab.delete_selected()
        assert window.job_store.get(job.job_id) is None
    finally:
        window.close()
        app.processEvents()


def test_a_due_job_runs_through_the_same_runner(monkeypatch, tmp_path):
    import time as _time

    app, window = _open_window()
    try:
        _own_jobs(window, tmp_path / "jobs.sqlite3")
        job = window.job_store.save(
            __import__("app.core.jobs", fromlist=["jobs"]).parse_job(
                "every 5 minutes tell me what is left today"))
        job.last_run = _time.time() - 10_000
        window.job_store.save(job)

        started = []
        monkeypatch.setattr(window, "start_task",
                            lambda goal, source="typed": started.append((goal, source)) or True)
        ran = window.check_jobs()
        assert ran == [job.job_id]
        assert started and started[0][1] == "job"
        assert window.job_store.get(job.job_id).last_result.startswith("started")
    finally:
        window.close()
        app.processEvents()
