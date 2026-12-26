"""The self-test proves the Windows layer, or names the exact call that broke."""
import sys

import pytest

from app.platform.pc_selftest import MARKER, PcSelfTest, SelfTestReport, Step, _describe


class FakeImage:
    def __init__(self, values):
        self._values = values

    def convert(self, mode):
        return self

    def resize(self, size):
        return self

    def getdata(self):
        return list(self._values)


class FakeDesktop:
    """Stands in for a real desktop so every path can be exercised on any machine."""

    def __init__(self, initial_title="Untitled - Notepad", typed_title="*Untitled - Notepad",
                 window_text=MARKER, image=None, fail_at=None, error=None,
                 dialog=True, exit_after_close=True):
        self.initial_title = initial_title
        self.typed_title = typed_title
        self.window_text = window_text
        self.image = image if image is not None else FakeImage(range(0, 200, 3))
        self.fail_at = fail_at
        if error is None:
            error = OSError(5, "Access is denied")
            error.winerror = 5          # the shape Windows raises
        self.error = error
        self.dialog = dialog
        self.exit_after_close = exit_after_close
        self.calls = []
        self.running = False
        self.typed = ""

    def _maybe_fail(self, name):
        self.calls.append(name)
        if self.fail_at == name:
            raise self.error

    def open_notepad(self):
        self._maybe_fail("open")
        self.running = True
        return "started notepad.exe (pid 1234)"

    def find_window(self, needle, timeout=None):
        self._maybe_fail("find")
        if not self.running:
            raise LookupError("no visible window matched 'notepad'")
        return self.initial_title

    def activate(self, title):
        self._maybe_fail("activate")
        return "focused " + title

    def type_text(self, text):
        self._maybe_fail("type")
        self.typed = text
        return "Typed %d characters" % len(text)

    def window_title_now(self):
        return self.typed_title

    def window_title(self, needle):
        self._maybe_fail("title")
        return self.typed_title if self.typed else self.initial_title

    def locate(self, name, title=""):
        self._maybe_fail("locate")
        if not self.running:
            raise LookupError("no window to look in")
        return 'button %r' % name, 1230, 12

    def click_at(self, x, y):
        self._maybe_fail("click")
        return "Clicked screen position %d, %d." % (x, y)

    def read_window_text(self, title):
        self._maybe_fail("read")
        return self.window_text

    def screenshot(self, path):
        self._maybe_fail("shot")
        return {"path": str(path), "size": (1280, 720), "image": self.image}

    def send_close(self, title):
        self._maybe_fail("close")
        return "sent alt+f4"

    def dismiss_save_dialog(self, timeout=4.0):
        self._maybe_fail("dialog")
        if not self.dialog:
            raise LookupError("the save prompt never offered a way to discard")
        if self.exit_after_close:
            self.running = False
        return "pressed 'don't save'"

    def alive(self):
        return self.running

    def force_close(self):
        self.running = False
        return "ended the notepad process"


def test_every_step_passes_on_a_working_desktop(tmp_path):
    desktop = FakeDesktop()
    report = PcSelfTest(desktop, screenshot_dir=tmp_path).run()
    assert report.ok, report.render()
    names = [step.name for step in report.steps]
    assert names[0] == "Open Notepad"
    assert "Confirm the text is in the window" in names
    assert "Click a control by its name" in names
    assert "Notepad has exited" in names
    assert report.screenshot.endswith(".png")
    assert "everything passed" in report.render()
    assert desktop.typed == MARKER


def test_a_failed_call_names_the_call_and_the_windows_error(tmp_path):
    desktop = FakeDesktop(fail_at="type")
    report = PcSelfTest(desktop, screenshot_dir=tmp_path).run()
    assert report.ok is False
    failure = report.first_failure()
    assert failure.name == "Type into it"
    assert "winerror 5" in failure.error
    assert "Access is denied" in failure.error
    assert "one step failed" in report.render()


def test_a_window_that_never_appears_is_reported_and_the_rest_is_skipped(tmp_path):
    desktop = FakeDesktop()
    desktop.running = False
    desktop.fail_at = "find"
    report = PcSelfTest(desktop, screenshot_dir=tmp_path).run()
    assert report.ok is False
    assert report.first_failure().name == "Wait for its window"
    skipped = [step.name for step in report.steps if step.state == "skipped"]
    assert "Type into it" in skipped
    assert "Capture the screen" in skipped
    assert any(step.name.startswith("Close Notepad") for step in report.steps)


def test_a_blank_capture_fails_the_capture_step(tmp_path):
    desktop = FakeDesktop(image=FakeImage([7] * 100))
    report = PcSelfTest(desktop, screenshot_dir=tmp_path).run()
    capture = next(step for step in report.steps if step.name == "Capture the screen")
    assert capture.state == "failed"
    assert "blank" in capture.detail


def test_a_title_that_did_not_change_is_a_failure(tmp_path):
    desktop = FakeDesktop(typed_title="Untitled - Notepad")
    report = PcSelfTest(desktop, screenshot_dir=tmp_path).run()
    title = next(step for step in report.steps if step.name == "Read the title back")
    assert title.state == "failed"
    assert "did not change" in title.detail


def test_a_marker_missing_from_the_accessibility_tree_fails(tmp_path):
    desktop = FakeDesktop(window_text="something else entirely")
    report = PcSelfTest(desktop, screenshot_dir=tmp_path).run()
    check = next(step for step in report.steps
                 if step.name == "Confirm the text is in the window")
    assert check.state == "failed"


def test_an_unreadable_tree_is_skipped_rather_than_claimed(tmp_path):
    desktop = FakeDesktop(fail_at="read")
    report = PcSelfTest(desktop, screenshot_dir=tmp_path).run()
    check = next(step for step in report.steps
                 if step.name == "Confirm the text is in the window")
    assert check.state == "skipped"
    assert "not checked here" in check.detail
    assert report.ok is True          # skipped is not a failure


def test_a_save_prompt_that_never_answers_still_closes_without_saving(tmp_path):
    desktop = FakeDesktop(dialog=False)
    report = PcSelfTest(desktop, screenshot_dir=tmp_path).run()
    close = next(step for step in report.steps
                 if step.name == "Close it without saving")
    assert close.ok
    assert "ended the notepad process" in close.detail
    assert "Save" not in close.detail


def test_the_report_is_one_line_per_step(tmp_path):
    report = PcSelfTest(FakeDesktop(), screenshot_dir=tmp_path).run()
    lines = [line for line in report.render().splitlines() if line.startswith("  ")]
    assert len(lines) == len(report.steps)
    assert all(("OK  " in line) or ("FIX " in line) or ("----" in line) for line in lines)


def test_an_error_without_a_winerror_is_still_described():
    assert "LookupError" in _describe(LookupError("no window"))
    error = OSError(2, "The system cannot find the file specified")
    error.winerror = 2
    described = _describe(error)
    assert "winerror 2" in described
    assert "cannot find the file" in described
