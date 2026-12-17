"""The error line has to say what broke.

"Something went wrong." landed at the exact moment he needed the fact, and it said
nothing. These tests hold the line to the failure the code actually saw, and hold the
technical text where he can still reach it.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NOVA_SKIP_DEFERRED_STARTUP", "1")

from app.ui.failure_words import failure_sentence

DOING = "answer that"


def test_a_network_failure_says_the_network():
    for reason in (
        "URLError: <urlopen error [Errno -3] Temporary failure in name resolution>",
        "ConnectionError: HTTPSConnectionPool host=api.example.com timed out",
        "no internet",
        "ssl: certificate verify failed",
    ):
        assert failure_sentence(reason, DOING) == "No internet right now.", reason


def test_a_permission_failure_says_admin_rights():
    for reason in (
        "PermissionError: [WinError 5] Access is denied: 'C:/Program Files/NOVA'",
        "this step requires admin rights",
    ):
        assert failure_sentence(reason, DOING) == "That folder needs admin rights.", reason


def test_a_missing_file_says_it_could_not_find_it():
    assert failure_sentence("FileNotFoundError: [Errno 2] No such file: 'a.pdf'", DOING) == \
        "Couldn't find that file."


def test_a_file_in_use_says_so():
    assert failure_sentence("[WinError 32] The process cannot access the file because it "
                            "is being used by another process", DOING) == \
        "That file is open in another program."


def test_a_full_disk_says_so():
    assert failure_sentence("OSError: [Errno 28] No space left on device", DOING) == \
        "The disk is full."


def test_a_refused_key_says_so():
    for reason in ("401 Unauthorized", "invalid api key", "403 Forbidden"):
        assert failure_sentence(reason, DOING) == "The key was refused.", reason


def test_a_missing_piece_says_so():
    assert failure_sentence("ModuleNotFoundError: No module named 'edge_tts'", DOING) == \
        "A piece it needs is missing."


def test_an_unrecognised_failure_says_what_it_was_doing():
    # Nothing here names a cause, so the line names the activity instead of apologising.
    assert failure_sentence("ValueError: bad plan", DOING) == "Couldn't answer that."
    assert failure_sentence("", "install the project's packages") == \
        "Couldn't install the project's packages."
    assert failure_sentence(None, "") == "That didn't finish."


def test_the_line_never_falls_back_to_the_old_apology():
    for reason in ("", "???", "ValueError: bad plan", "timeout", None):
        assert "Something went wrong" not in failure_sentence(reason, DOING)


def test_the_window_puts_the_reason_on_the_line_and_the_detail_in_the_tooltip():
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication

    from app.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    QStandardPaths.setTestModeEnabled(True)
    window = MainWindow()
    try:
        window._set_orb_state("error", "[WinError 5] Access is denied: 'C:/Program Files'",
                              "install the project's packages")
        app.processEvents()
        assert window.home_state.text() == "That folder needs admin rights."
        tip = window.home_state.toolTip()
        assert "WinError 5" in tip
        assert "install the project's packages" in tip
        assert " at " in tip  # the time is kept, just not in the sentence

        # A state that is not a failure clears the tooltip again.
        window._set_orb_state("idle")
        app.processEvents()
        assert window.home_state.text() == "Ready, sir."
        assert window.home_state.toolTip() == ""
    finally:
        window.close()
        app.processEvents()
