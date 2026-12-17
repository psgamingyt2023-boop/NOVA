"""Close what the suite opens, so a shutdown fault has nowhere to hide.

A Windows run has been ending with every test passing and the process aborting at exit
(0xC0000409), with nothing printed, because the abort happens after Python's own handlers
are off. The likeliest shape of that fault is a widget or a timer still alive when Qt tears
the application down, so these hooks close every window a test left behind and quit the
application deliberately at the end of the session. If the abort goes away, that was it. If
it does not, it is somewhere else and this costs nothing.
"""

import faulthandler

import pytest

# If anything dies in a way the exit code does not explain, print where.
faulthandler.enable()


def _close_everything():
    """Close and delete every window, and let Qt finish what that queued."""
    try:
        from PySide6.QtWidgets import QApplication
    except Exception:                                          # noqa: BLE001
        return
    app = QApplication.instance()
    if app is None:
        return
    app.processEvents()
    for widget in list(app.topLevelWidgets()):
        try:
            widget.close()
            widget.deleteLater()
        except RuntimeError:
            continue
    app.processEvents()
    try:
        app.sendPostedEvents()
    except Exception:                                          # noqa: BLE001
        pass
    app.processEvents()


def _wait_for_workers(timeout_ms=10_000):
    """A step thread still running when the process ends is the same fault shape."""
    try:
        from app.ui.task_step_worker import wait_for_all
    except Exception:                                          # noqa: BLE001
        return []
    return wait_for_all(timeout_ms)


@pytest.fixture(autouse=True)
def _no_window_outlives_its_test():
    yield
    stuck = _wait_for_workers()
    _close_everything()
    assert not stuck, "a step worker was still running after this test"


def pytest_sessionfinish(session, exitstatus):
    _wait_for_workers()
    _close_everything()
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is not None:
            app.quit()
    except Exception:                                          # noqa: BLE001
        pass
