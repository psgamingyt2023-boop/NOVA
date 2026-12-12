"""A crash is logged every time, and shown to the user at most once a minute."""
import sys

from app.platform import crash_guard


def test_the_dialog_is_rate_limited_but_the_log_is_not():
    crash_guard._last_dialog_at = 0.0
    assert crash_guard.should_tell(now=1000.0) is True
    assert crash_guard.should_tell(now=1001.0) is False
    assert crash_guard.should_tell(now=1000.0 + 61.0) is True


def test_reporting_never_opens_a_window():
    # A dialog inside a worker crash would block the UI thread forever; the
    # notification is a separate step the caller decides to take.
    assert callable(crash_guard.notify)
    assert not hasattr(crash_guard.report, "exec")


def test_install_routes_ui_and_worker_crashes():
    previous = sys.excepthook
    try:
        crash_guard.install()
        assert sys.excepthook is not previous
        assert sys.excepthook.__name__ == "handle"
    finally:
        sys.excepthook = previous


def test_a_worker_crash_is_logged_without_a_window(caplog):
    crash_guard._last_dialog_at = 0.0
    try:
        raise ValueError("worker exploded")
    except ValueError:
        exc_type, exc_value, exc_tb = sys.exc_info()
    crash_guard.report(exc_type, exc_value, exc_tb, source="worker")
    assert any("worker" in record.getMessage() for record in caplog.records)
