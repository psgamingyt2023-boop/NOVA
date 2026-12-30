"""The six things NOVA can do on this PC, and the one place that knows how.

Nothing here decides *whether* an action may run: that is AutonomyActions, and it
is the same door every other unattended action goes through. This module only
knows how to do the thing, and how to say plainly when it cannot.

Two drivers, because NOVA runs on two kinds of machine:
  - WindowsDriver: the Win32 modules NOVA already ships (desktop_control).
  - LinuxDriver: xdotool and the X display, which is also how this is tested.

Every method either does the thing and says what it did, or raises PcUnavailable
with a sentence written for him.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any, Protocol

#: How long one desktop command may take before it is called stuck.
_TIMEOUT_S = 25

#: A single typing action longer than this is refused: a card names what it types.
MAX_TEXT = 4000

#: Combinations NOVA will not press, card or no card: the Windows security screen
#: and the lock screen take the machine away from him.
_REFUSED_COMBOS = ("ctrl+alt+delete", "ctrl+alt+del", "alt+ctrl+delete", "super+l", "win+l")


class PcUnavailable(Exception):
    """This PC cannot do that right now, and the message says why."""


class Driver(Protocol):
    """What a machine has to be able to do. One method per action."""

    def open_app(self, name: str) -> str: ...

    def focus_window(self, title: str) -> str: ...

    def type_text(self, text: str) -> str: ...

    def press_keys(self, combo: str) -> str: ...

    def click_at(self, x: int, y: int) -> str: ...

    def screenshot(self, target: Path) -> str: ...


def _screen_size() -> tuple[int, int]:
    try:
        from PIL import ImageGrab

        with ImageGrab.grab() as shot:
            return shot.width, shot.height
    except Exception as exc:  # noqa: BLE001 - any failure here means "no screen"
        raise PcUnavailable("NOVA cannot see this screen: no display is available") from exc


class LinuxDriver:
    """A real X display driven with xdotool, and screenshots with PIL."""

    def _run(self, args: list[str]) -> str:
        try:
            done = subprocess.run(args, capture_output=True, text=True, timeout=_TIMEOUT_S)
        except FileNotFoundError as exc:
            raise PcUnavailable("this machine has no desktop control tool (xdotool) installed") from exc
        except subprocess.TimeoutExpired as exc:
            raise PcUnavailable("the desktop did not answer in time") from exc
        if done.returncode != 0:
            raise PcUnavailable((done.stderr or done.stdout).strip() or "the desktop refused that")
        return done.stdout.strip()

    def open_app(self, name: str) -> str:
        name = name.strip()
        if not name:
            raise PcUnavailable("no app was named")
        found = shutil.which(name)
        if found:
            try:
                subprocess.Popen(  # nosemgrep
                    [found], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except OSError as exc:
                raise PcUnavailable(f"{name} would not start: {exc}") from exc
            return f"started {Path(found).name}"
        # Not a command on the PATH: let NOVA's own app finder look at the menus.
        from ultron.server import pc_control

        said = f"open {name}"
        result: Any = pc_control.run("open_app", {"name": name}, said)
        if isinstance(result, dict):
            raise PcUnavailable("that app needs a decision NOVA cannot make here")
        if "couldn't find" in str(result):
            raise PcUnavailable(str(result))
        return str(result)

    def focus_window(self, title: str) -> str:
        ids = self._run(["xdotool", "search", "--name", title]).splitlines()
        if not ids:
            raise PcUnavailable(f"no window called {title!r} is open")
        window = ids[-1].strip()
        try:
            self._run(["xdotool", "windowactivate", "--sync", window])
        except PcUnavailable:
            # No window manager to hand focus over (a bare session): ask the X server
            # directly, and raise the window so it is not behind another one.
            self._run(["xdotool", "windowfocus", "--sync", window])
            self._run(["xdotool", "windowraise", window])
        return f"brought {title!r} to the front"

    def type_text(self, text: str) -> str:
        if not text:
            raise PcUnavailable("there was nothing to type")
        if len(text) > MAX_TEXT:
            raise PcUnavailable(f"that is more than {MAX_TEXT} characters, which is more than one card should carry")
        self._run(["xdotool", "type", "--clearmodifiers", "--delay", "15", "--", text])
        return f"typed {len(text)} characters"

    def press_keys(self, combo: str) -> str:
        keys = combo.strip().lower()
        if not keys:
            raise PcUnavailable("no key combination was named")
        if keys.replace(" ", "") in _REFUSED_COMBOS:
            raise PcUnavailable(f"NOVA will not press {combo}: that takes the machine away from you")
        self._run(["xdotool", "key", "--clearmodifiers", keys])
        return f"pressed {combo}"

    def click_at(self, x: int, y: int) -> str:
        width, height = _screen_size()
        if not (0 <= x < width and 0 <= y < height):
            raise PcUnavailable(f"{x},{y} is not on this screen ({width}x{height})")
        self._run(["xdotool", "mousemove", "--sync", str(x), str(y), "click", "1"])
        return f"clicked {x},{y}"

    def screenshot(self, target: Path) -> str:
        try:
            from PIL import ImageGrab

            with ImageGrab.grab() as shot:
                target.parent.mkdir(parents=True, exist_ok=True)
                shot.save(target)
                size = f"{shot.width}x{shot.height}"
        except PcUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise PcUnavailable(f"NOVA could not take a screenshot: {exc}") from exc
        return f"saved a {size} screenshot to {target}"


class WindowsDriver:
    """The Win32 side NOVA already ships, called through its own modules."""

    def _desktop(self):  # noqa: ANN202 - lazily imported, Windows only
        try:
            from ultron.server import desktop_control
        except Exception as exc:  # noqa: BLE001 - a missing dependency is "cannot"
            raise PcUnavailable(f"this PC cannot be driven: {exc}") from exc
        return desktop_control

    def open_app(self, name: str) -> str:
        from ultron.server import pc_control

        said = f"open {name}"
        result: Any = pc_control.run("open_app", {"name": name}, said)
        if isinstance(result, dict):
            raise PcUnavailable("that app needs a decision NOVA cannot make here")
        if "couldn't find" in str(result):
            raise PcUnavailable(str(result))
        return str(result)

    def focus_window(self, title: str) -> str:
        desktop = self._desktop()
        window = desktop.app_window(title)
        if not window:
            raise PcUnavailable(f"no window called {title!r} is open")
        if not desktop.focus(int(window)):
            raise PcUnavailable(f"{title!r} would not come to the front")
        return f"brought {title!r} to the front"

    def type_text(self, text: str) -> str:
        if not text:
            raise PcUnavailable("there was nothing to type")
        if len(text) > MAX_TEXT:
            raise PcUnavailable(f"that is more than {MAX_TEXT} characters, which is more than one card should carry")
        self._desktop().type_text(text)
        return f"typed {len(text)} characters"

    def press_keys(self, combo: str) -> str:
        keys = combo.strip().lower()
        if not keys:
            raise PcUnavailable("no key combination was named")
        if keys.replace(" ", "") in _REFUSED_COMBOS:
            raise PcUnavailable(f"NOVA will not press {combo}: that takes the machine away from you")
        self._desktop().press(combo)
        return f"pressed {combo}"

    def click_at(self, x: int, y: int) -> str:
        width, height = _screen_size()
        if not (0 <= x < width and 0 <= y < height):
            raise PcUnavailable(f"{x},{y} is not on this screen ({width}x{height})")
        self._desktop().click_at(x, y)
        return f"clicked {x},{y}"

    def screenshot(self, target: Path) -> str:
        try:
            from PIL import ImageGrab

            with ImageGrab.grab(all_screens=True) as shot:
                target.parent.mkdir(parents=True, exist_ok=True)
                shot.save(target)
                size = f"{shot.width}x{shot.height}"
        except Exception as exc:  # noqa: BLE001
            raise PcUnavailable(f"NOVA could not take a screenshot: {exc}") from exc
        return f"saved a {size} screenshot to {target}"


def default_driver() -> Driver:
    """The driver for this machine. Windows uses Win32, everything else the X display."""
    import sys

    return WindowsDriver() if sys.platform == "win32" else LinuxDriver()
