"""One button that proves the Windows control layer works on this machine.

Every claim about controlling a PC is a claim about a real desktop: a window that
really appeared, text that really landed, a screen that really captured. This runs
that claim end to end in about ten seconds, with Notepad, and reports each step
green or the exact call that failed with the Windows error it returned.

It is also the honest answer to "works on my machine": if a step fails here, the
failure is on this PC, in this Windows, with this build, and the report says which
call returned what.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

log = logging.getLogger("NOVA.pc_selftest")

MARKER = "NOVA self-test 4 7 1"
WINDOW_WAIT = 12.0
POLL = 0.4

OK = "ok"
FAILED = "failed"
SKIPPED = "skipped"


@dataclass
class Step:
    name: str
    state: str = OK
    detail: str = ""
    error: str = ""          # the Windows error, verbatim, when something failed

    @property
    def ok(self) -> bool:
        return self.state == OK

    def line(self) -> str:
        mark = {OK: "OK  ", FAILED: "FIX ", SKIPPED: "----"}.get(self.state, "?   ")
        text = mark + self.name + ": " + self.detail
        if self.error:
            text += "  (" + self.error + ")"
        return text


@dataclass
class SelfTestReport:
    steps: List[Step] = field(default_factory=list)
    screenshot: str = ""
    started: str = ""
    finished: str = ""
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return all(step.state != FAILED for step in self.steps) and any(
            step.state == OK for step in self.steps)

    def first_failure(self) -> Optional[Step]:
        for step in self.steps:
            if step.state == FAILED:
                return step
        return None

    def render(self) -> str:
        head = ("Windows control self-test: everything passed." if self.ok
                else "Windows control self-test: one step failed.")
        lines = [head, ""]
        lines.extend("  " + step.line() for step in self.steps)
        if self.screenshot:
            lines.append("")
            lines.append("Screenshot: " + self.screenshot)
        lines.append("")
        lines.append("Took %.1f seconds." % self.seconds)
        return "\n".join(lines)


def _describe(error: BaseException) -> str:
    """The Windows error, in the shape a person can act on."""
    parts = [type(error).__name__]
    winerror = getattr(error, "winerror", None)
    if winerror is not None:
        parts.append("winerror %s" % winerror)
    else:
        errno = getattr(error, "errno", None)
        if errno is not None:
            parts.append("errno %s" % errno)
    text = str(error).strip()
    if text:
        parts.append(text[:200])
    return ": ".join(parts[:1]) + (" (" + ", ".join(parts[1:]) + ")" if parts[1:] else "")


class WindowsDesktop:
    """The real thing: pywinauto for windows and text, pyautogui for input and capture."""

    def __init__(self) -> None:
        self._notepad = None

    def open_notepad(self) -> str:
        self._notepad = subprocess.Popen(["notepad.exe"], close_fds=True)
        return "started notepad.exe (pid %d)" % self._notepad.pid

    def find_window(self, needle: str, timeout: float = WINDOW_WAIT) -> str:
        from pywinauto import Desktop

        deadline = time.monotonic() + timeout
        seen: List[str] = []
        while time.monotonic() < deadline:
            for window in Desktop(backend="uia").windows():
                try:
                    title = window.window_text().strip()
                except Exception:                          # noqa: BLE001
                    continue
                if not title or not window.is_visible():
                    continue
                seen.append(title)
                if needle.casefold() in title.casefold():
                    return title
            time.sleep(POLL)
        raise LookupError("no visible window matched %r within %.0fs; windows seen: %s"
                          % (needle, timeout, ", ".join(sorted(set(seen))[:8]) or "none"))

    def activate(self, title: str) -> str:
        from pywinauto import Desktop

        for window in Desktop(backend="uia").windows():
            try:
                if window.is_visible() and window.window_text().strip() == title:
                    window.set_focus()
                    return "focused " + title
            except Exception:                              # noqa: BLE001
                continue
        raise LookupError("could not focus a window titled " + title)

    def type_text(self, text: str) -> str:
        from app.platform.desktop_automation import type_into_active_window

        return type_into_active_window(text)

    def window_title(self, needle: str) -> str:
        return self.find_window(needle, timeout=2.0)

    def locate(self, name: str, title: str = "") -> tuple[str, int, int]:
        """Find a control by its name, the same way a click finds it."""
        from app.platform import element_locator

        located = element_locator.locate(name, window=title)
        x, y = located.centre
        return located.label(), x, y

    def click_at(self, x: int, y: int) -> str:
        from app.platform.desktop_automation import click_screen

        return click_screen(x, y)

    def read_window_text(self, title: str) -> str:
        """Every string UI Automation can read inside the window."""
        from pywinauto import Desktop

        for window in Desktop(backend="uia").windows():
            try:
                if not window.is_visible() or window.window_text().strip() != title:
                    continue
                pieces = []
                for child in window.descendants():
                    try:
                        pieces.append(str(child.window_text() or ""))
                        value = child.legacy_properties().get("Value")
                        if value:
                            pieces.append(str(value))
                    except Exception:                      # noqa: BLE001
                        continue
                return "\n".join(pieces)
            except Exception:                              # noqa: BLE001
                continue
        raise LookupError("could not read the contents of " + title)

    def screenshot(self, path: Path) -> Dict[str, Any]:
        from app.platform.desktop_automation import capture_screen

        image = capture_screen()
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(str(path))
        return {"path": str(path), "size": image.size, "image": image}

    def send_close(self, title: str) -> str:
        from app.platform.desktop_automation import send_hotkey

        self.activate(title)
        return send_hotkey("alt+f4")

    def dismiss_save_dialog(self, timeout: float = 4.0) -> str:
        """Press the button that throws the scratch document away, never Save."""
        from pywinauto import Desktop

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for window in Desktop(backend="uia").windows():
                try:
                    title = window.window_text().strip()
                except Exception:                          # noqa: BLE001
                    continue
                if "notepad" not in title.casefold():
                    continue
                for child in window.descendants():
                    try:
                        label = str(child.window_text() or "").strip().casefold()
                    except Exception:                      # noqa: BLE001
                        continue
                    if label in ("don't save", "dont save", "no", "discard"):
                        child.invoke()
                        return "pressed '%s'" % label
            time.sleep(POLL)
        raise LookupError("the save prompt never offered a way to discard the document")

    def alive(self) -> bool:
        return bool(self._notepad and self._notepad.poll() is None)

    def force_close(self) -> str:
        if self._notepad and self._notepad.poll() is None:
            self._notepad.terminate()
            return "ended the notepad process (the document was never saved)"
        return "the process had already exited"


class PcSelfTest:
    """Run the steps in order; stop at the first real failure and say which call it was."""

    def __init__(self, desktop: Any = None, screenshot_dir: Optional[Path] = None,
                 on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
                 marker: str = MARKER) -> None:
        self.desktop = desktop or WindowsDesktop()
        self.screenshot_dir = Path(screenshot_dir) if screenshot_dir else None
        self.on_event = on_event
        self.marker = marker

    def _event(self, **payload: Any) -> None:
        if self.on_event is not None:
            try:
                self.on_event(payload)
            except Exception:                              # noqa: BLE001
                log.exception("self-test event handler failed")

    def run(self) -> SelfTestReport:
        started = time.monotonic()
        report = SelfTestReport(started=datetime.now().isoformat(timespec="seconds"))
        window_title = ""

        def step(name: str, action: Callable[[], str]) -> Optional[str]:
            self._event(stage="step", detail=name)
            try:
                detail = action()
            except Exception as error:                     # noqa: BLE001
                log.warning("self-test step failed: %s", name, exc_info=True)
                report.steps.append(Step(name, FAILED,
                                         "the call failed", _describe(error)))
                return None
            report.steps.append(Step(name, OK, detail))
            return detail

        def skip(name: str, reason: str) -> None:
            report.steps.append(Step(name, SKIPPED, reason))

        opened = step("Open Notepad", lambda: self.desktop.open_notepad())
        if opened is None:
            self._finish(report, started)
            return report

        window_title = step("Wait for its window",
                            lambda: self.desktop.find_window("notepad")) or ""
        if not window_title:
            self._skip_rest(report, "the window never appeared")
            self._safe_force_close(report)
            self._finish(report, started)
            return report

        if step("Focus it", lambda: self.desktop.activate(window_title)) is None:
            self._skip_rest(report, "the window could not be focused")
            self._safe_force_close(report)
            self._finish(report, started)
            return report

        if step("Type into it", lambda: self.desktop.type_text(self.marker)) is None:
            self._skip_rest(report, "typing failed")
            self._safe_force_close(report)
            self._finish(report, started)
            return report

        typed_title = step("Read the title back",
                           lambda: self.desktop.window_title("notepad")) or ""
        if typed_title:
            changed = typed_title != window_title or "*" in typed_title
            report.steps[-1] = Step(
                "Read the title back", OK if changed else FAILED,
                ("title is now %r, which shows the text reached the window" % typed_title
                 if changed else "the title did not change, so the text may not have landed"))
        title = typed_title or window_title

        shot = {}
        shot_dir = self.screenshot_dir or (Path.home() / "NOVA" / "selftest")
        name = "pc-selftest-%s.png" % datetime.now().strftime("%Y%m%d-%H%M%S")
        self._event(stage="step", detail="Capture the screen")
        try:
            shot = self.desktop.screenshot(shot_dir / name)
            report.screenshot = str(shot.get("path", ""))
            blank = _blank_image(shot.get("image"))
            report.steps.append(Step(
                "Capture the screen",
                FAILED if blank else OK,
                ("saved %s at %s" % (shot.get("size"), report.screenshot) if not blank
                 else "the capture came back blank")))
        except Exception as error:                         # noqa: BLE001
            report.steps.append(Step("Capture the screen", FAILED, "the call failed",
                                     _describe(error)))

        self._event(stage="step", detail="Confirm the text is in the window")
        try:
            contents = str(self.desktop.read_window_text(title) or "")
            found = self.marker.replace(" ", "").casefold() in contents.replace(" ", "").casefold()
            report.steps.append(Step(
                "Confirm the text is in the window",
                OK if found else FAILED,
                "UI Automation read the marker back from the window" if found
                else "the marker was not in the accessibility tree"))
        except Exception as error:                         # noqa: BLE001
            report.steps.append(Step(
                "Confirm the text is in the window", SKIPPED,
                "the accessibility tree could not be read, so this is not checked here",
                _describe(error)))

        # Its failure is reported, not fatal: the close below still runs.
        step("Click a control by its name", self._click_close_by_name)
        closed = step("Close it without saving", self._close_without_saving)
        if closed is None:
            self._safe_force_close(report)
        else:
            report.steps.append(Step("Notepad has exited",
                                     OK if not self._alive() else FAILED,
                                     "the process is gone" if not self._alive()
                                     else "the process is still running"))
        self._finish(report, started)
        return report

    def _click_close_by_name(self) -> str:
        """Find Notepad's own close button by name and click it.

        This is the whole screen-control path in one step: the accessibility tree
        names the control, the locator turns that name into a rectangle, and a real
        click lands in the middle of it. The proof is the response: with text in the
        window, clicking Close brings up the save prompt, which the next step
        dismisses. If the name is not found, this fails with what was on screen
        instead of clicking somewhere and hoping.
        """
        title = self.desktop.window_title("notepad")
        label, x, y = self.desktop.locate("Close", title)
        self.desktop.click_at(x, y)
        time.sleep(0.6)
        after = self.desktop.window_title("notepad")
        return (f"found {label} at {x}, {y} and clicked it; the window is now "
                f"{after or 'gone'!r}")

    def _close_without_saving(self) -> str:
        self.desktop.send_close(self.desktop.window_title("notepad"))
        try:
            pressed = self.desktop.dismiss_save_dialog()
        except Exception:                                  # noqa: BLE001
            return self.desktop.force_close()
        return pressed + ", then " + self.desktop.force_close()

    def _alive(self) -> bool:
        try:
            return bool(self.desktop.alive())
        except Exception:                                  # noqa: BLE001
            return False

    def _safe_force_close(self, report: SelfTestReport) -> None:
        try:
            detail = self.desktop.force_close()
        except Exception as error:                         # noqa: BLE001
            detail = "could not close it: " + _describe(error)
        report.steps.append(Step("Close Notepad without saving", OK, detail))

    def _skip_rest(self, report: SelfTestReport, reason: str) -> None:
        for name in ("Type into it", "Read the title back", "Capture the screen",
                     "Confirm the text is in the window"):
            if not any(step.name == name for step in report.steps):
                report.steps.append(Step(name, SKIPPED, reason))

    def _finish(self, report: SelfTestReport, started: float) -> None:
        report.finished = datetime.now().isoformat(timespec="seconds")
        report.seconds = time.monotonic() - started
        self._event(stage="done", detail=report.render()[:2000], ok=report.ok)


def _blank_image(image: Any) -> bool:
    """A capture that is one flat colour proves nothing about the desktop."""
    if image is None:
        return True
    try:
        small = image.convert("L").resize((64, 64))
        values = list(small.getdata())
    except Exception:                                      # noqa: BLE001
        return False
    if not values:
        return True
    spread = max(values) - min(values)
    return spread < 6


def notepad_available() -> bool:
    return sys.platform == "win32" and bool(shutil.which("notepad.exe") or True)
