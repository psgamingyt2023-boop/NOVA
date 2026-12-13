"""Keep a crash in a dialog and a log file, never a stack trace on screen.

A packaged Windows app has no console: an unhandled exception in a Qt slot would
otherwise either kill the process silently or leave a frozen window. This hook
logs the full traceback and tells the user one plain sentence, once a minute, so
a loop of errors cannot bury the window in dialogs.
"""
import logging
import sys
import threading
import time

log = logging.getLogger("NOVA.crash")

_last_dialog_at = 0.0
_last_dialog_seconds = 60.0


def should_tell(now=None):
    """Rate-limit the dialog, not the log."""
    global _last_dialog_at
    now = time.monotonic() if now is None else now
    if now - _last_dialog_at < _last_dialog_seconds:
        return False
    _last_dialog_at = now
    return True


def report(exc_type, exc_value, exc_traceback, source="ui"):
    """Log the crash. Always. Never blocks, never opens a window."""
    log.critical(
        "Unhandled %s exception", source, exc_info=(exc_type, exc_value, exc_traceback)
    )


def notify():
    """Tell the user once, calmly, at most once a minute."""
    if not should_tell():
        return
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        if QApplication.instance() is None:
            return
        box = QMessageBox()
        box.setWindowTitle("NOVA hit a problem")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(
            "Something broke in that last step, Sir. NOVA is still running and the "
            "details are in the log."
        )
        box.setInformativeText("Log: %s" % log_hint())
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()
    except Exception:                                          # noqa: BLE001
        log.exception("The crash dialog itself failed")


def log_hint():
    try:
        from app.core.logging_setup import log_directory

        return str(log_directory() / "nova.log")
    except Exception:                                          # noqa: BLE001
        return "NOVA logs folder"


def install():
    """Route both UI-thread and worker-thread crashes through the same report."""
    previous = sys.excepthook

    def handle(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            previous(exc_type, exc_value, exc_traceback)
            return
        report(exc_type, exc_value, exc_traceback, source="ui")
        notify()

    sys.excepthook = handle

    def handle_thread(args):
        report(args.exc_type, args.exc_value, args.exc_traceback, source="worker")
        notify()

    threading.excepthook = handle_thread
    log.info("Crash guard installed")
