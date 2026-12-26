"""Driving the user's applications, in the order that keeps it honest.

The hierarchy is fixed, and it is a rule rather than a preference:

  1. the accessibility tree   - the app's own published structure. Names, roles,
                                values. If an element is there, use it.
  2. keyboard and clipboard   - real keystrokes and a real paste, when the app
                                exposes nothing usable.
  3. coordinates              - a pixel click, last, and only when the first two
                                cannot reach the target.

Coordinates are last because they are the only tier that silently hits the wrong
thing when a window moves, a theme changes or a dialog opens. Every action
records which tier it used, so the user can see when NOVA fell back.

On Windows the accessibility tree comes from UI Automation through the
`uiautomation` package (a thin COM wrapper). It is optional: without it, NOVA
reports that the tree tier is unavailable rather than pretending, and falls back
to keys and clipboard. On anything that is not Windows this module raises
PlatformUnsupported with a plain message instead of failing somewhere deep.
"""
from __future__ import annotations

import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any, Iterable, Optional, Sequence

IS_WINDOWS = sys.platform == "win32"

TIER_TREE = "accessibility"
TIER_KEYS = "keyboard"
TIER_POINT = "coordinates"


class PlatformUnsupported(RuntimeError):
    """This machine cannot do that, and saying so is better than a half-drive."""


class ElementNotFound(RuntimeError):
    pass


@dataclass(frozen=True)
class Element:
    """One node the accessibility tree published."""
    name: str
    control_type: str = ""
    value: str = ""
    automation_id: str = ""
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    ref: Any = None
    window: str = ""

    def describe(self) -> str:
        bits = [self.control_type or "element", repr(self.name)]
        if self.value:
            bits.append(f"value={self.value[:40]!r}")
        return " ".join(bits)


class UiDriver:
    """The interface the rest of the layer uses. Two real implementations."""

    tier = TIER_TREE

    # -- capability --------------------------------------------------------
    def available(self) -> bool:
        return False

    def why_unavailable(self) -> str:
        return "No UI driver on this machine."

    def tree_available(self) -> bool:
        return False

    # -- reading -----------------------------------------------------------
    def list_windows(self) -> list[str]:
        raise PlatformUnsupported(self.why_unavailable())

    def find(self, name: str = "", control_type: str = "",
             window: str = "") -> Element:
        raise PlatformUnsupported(self.why_unavailable())

    def read_window_text(self, window: str = "", limit: int = 4000) -> str:
        raise PlatformUnsupported(self.why_unavailable())

    def walk(self, window: str = "", limit: int = 200,
             max_depth: int = 9) -> list[Element]:
        """Every named control the app publishes, with its rectangle."""
        raise PlatformUnsupported(self.why_unavailable())

    def foreground_window(self) -> str:
        """The title of the window he is looking at, so an unnamed action lands there."""
        raise PlatformUnsupported(self.why_unavailable())

    # -- acting ------------------------------------------------------------
    def focus_window(self, window: str) -> str:
        raise PlatformUnsupported(self.why_unavailable())

    def invoke(self, element: Element) -> str:
        raise PlatformUnsupported(self.why_unavailable())

    def set_value(self, element: Element, text: str) -> str:
        raise PlatformUnsupported(self.why_unavailable())

    def type_text(self, text: str) -> str:
        raise PlatformUnsupported(self.why_unavailable())

    def send_keys(self, spec: str) -> str:
        raise PlatformUnsupported(self.why_unavailable())

    def clipboard_write(self, text: str) -> str:
        raise PlatformUnsupported(self.why_unavailable())

    def clipboard_read(self) -> str:
        raise PlatformUnsupported(self.why_unavailable())

    def click(self, x: int, y: int, double: bool = False) -> str:
        raise PlatformUnsupported(self.why_unavailable())


class UnsupportedDriver(UiDriver):
    """What every other platform gets: an honest refusal, not a fake success."""

    def __init__(self, reason: str = "") -> None:
        self.reason = reason or (
            "Driving other applications needs Windows: NOVA uses the Windows "
            "accessibility tree, the Windows clipboard and Windows keystrokes."
        )

    def why_unavailable(self) -> str:
        return self.reason


class WindowsUiDriver(UiDriver):
    """Accessibility tree first, keys and clipboard second, coordinates last."""

    def __init__(self, tree: Any = None, keyboard: Any = None,
                 clipboard: Any = None, mouse: Any = None,
                 sleep: Any = time.sleep) -> None:
        self._tree = tree
        self._keyboard = keyboard
        self._clipboard = clipboard
        self._mouse = mouse
        self._sleep = sleep
        self.tier = TIER_TREE
        self.last_tier = TIER_TREE

    # -- lazy pieces, so importing this costs nothing on a machine without them
    def _uia(self) -> Any:
        if self._tree is None:
            try:
                import uiautomation as auto                  # type: ignore
            except Exception as error:                        # noqa: BLE001
                raise PlatformUnsupported(
                    "The Windows accessibility tree needs the 'uiautomation' "
                    "package (pip install uiautomation). NOVA will use keys and "
                    "the clipboard instead."
                ) from error
            self._tree = auto
        return self._tree

    def _keys(self) -> Any:
        if self._keyboard is None:
            try:
                import pyautogui                            # type: ignore
            except Exception as error:                        # noqa: BLE001
                raise PlatformUnsupported(
                    "Sending keystrokes needs the 'pyautogui' package."
                ) from error
            self._keyboard = pyautogui
        return self._keyboard

    def _board(self) -> Any:
        if self._clipboard is None:
            try:
                import pyperclip                            # type: ignore
            except Exception as error:                        # noqa: BLE001
                raise PlatformUnsupported(
                    "Reading and writing the clipboard needs the 'pyperclip' package."
                ) from error
            self._clipboard = pyperclip
        return self._clipboard

    def _pointer(self) -> Any:
        if self._mouse is None:
            self._mouse = self._keys()
        return self._mouse

    # -- capability --------------------------------------------------------
    def available(self) -> bool:
        return IS_WINDOWS

    def why_unavailable(self) -> str:
        if IS_WINDOWS:
            return "The Windows UI driver is available."
        return UnsupportedDriver().reason

    def tree_available(self) -> bool:
        try:
            self._uia()
            return True
        except PlatformUnsupported:
            return False

    # -- reading -----------------------------------------------------------
    def list_windows(self) -> list[str]:
        auto = self._uia()
        self.last_tier = TIER_TREE
        names: list[str] = []
        for window in auto.GetRootControl().GetChildren():
            try:
                title = str(window.Name or "").strip()
            except Exception:                                  # noqa: BLE001
                continue
            if title:
                names.append(title)
        return names

    def find(self, name: str = "", control_type: str = "",
             window: str = "") -> Element:
        auto = self._uia()
        root = auto.GetRootControl()
        if window:
            found = auto.WindowControl(searchDepth=1, Name=window)
            if not found.Exists(3):
                raise ElementNotFound(f"No window titled {window!r}.")
            root = found
        kwargs: dict[str, Any] = {"searchDepth": 12}
        if name:
            kwargs["Name"] = name
        if control_type:
            kwargs["ControlTypeName"] = control_type
        element = root.Control(**kwargs) if kwargs.keys() - {"searchDepth"} else root
        if not element.Exists(3):
            raise ElementNotFound(
                f"Nothing in {window or 'any window'} matched "
                f"{name or control_type!r}.")
        self.last_tier = TIER_TREE
        rect = (0, 0, 0, 0)
        try:
            box = element.BoundingRectangle
            rect = (int(box.left), int(box.top), int(box.width()), int(box.height()))
        except Exception:                                       # noqa: BLE001
            pass
        return Element(
            name=str(getattr(element, "Name", "") or ""),
            control_type=str(getattr(element, "ControlTypeName", "") or ""),
            value=str(getattr(element, "ValuePattern", None).Value
                      if getattr(element, "ValuePattern", None) else ""),
            automation_id=str(getattr(element, "AutomationId", "") or ""),
            rect=rect, ref=element, window=window,
        )

    def walk(self, window: str = "", limit: int = 200,
             max_depth: int = 9) -> list[Element]:
        """Breadth-first over the app's own tree: names, kinds, rectangles.

        Depth-limited and capped, because a browser tab publishes thousands of
        nodes and the one being looked for is nearly always near the top. An
        unnamed or zero-sized node is skipped: it cannot be clicked.
        """
        auto = self._uia()
        root = auto.GetRootControl()
        if window:
            found = auto.WindowControl(searchDepth=1, Name=window)
            if not found.Exists(3):
                raise ElementNotFound(f"No window titled {window!r}.")
            root = found
        out: list[Element] = []
        queue: list[tuple[Any, int]] = [(root, 0)]
        while queue and len(out) < limit:
            node, depth = queue.pop(0)
            if depth >= max_depth:
                continue
            try:
                children = node.GetChildren()
            except Exception:                                # noqa: BLE001
                continue
            for child in children or []:
                try:
                    name = str(child.Name or "").strip()
                    kind = str(getattr(child, "ControlTypeName", "") or "")
                except Exception:                            # noqa: BLE001
                    continue
                rect = (0, 0, 0, 0)
                try:
                    box = child.BoundingRectangle
                    rect = (int(box.left), int(box.top),
                            int(box.width()), int(box.height()))
                except Exception:                            # noqa: BLE001
                    pass
                if name and rect[2] > 0 and rect[3] > 0:
                    out.append(Element(name=name, control_type=kind, rect=rect,
                                       ref=child, window=window))
                queue.append((child, depth + 1))
        self.last_tier = TIER_TREE
        return out

    def foreground_window(self) -> str:
        """The window in front, by title. An action with no window named uses it."""
        auto = self._uia()
        try:
            node = auto.GetForegroundControl()
        except Exception:                                    # noqa: BLE001
            return ""
        for _ in range(12):
            if node is None:
                break
            try:
                if str(getattr(node, "ControlTypeName", "") or "") == "WindowControl":
                    return str(getattr(node, "Name", "") or "").strip()
                node = node.GetParentControl()
            except Exception:                                # noqa: BLE001
                break
        try:
            return str(getattr(node, "Name", "") or "").strip()
        except Exception:                                    # noqa: BLE001
            return ""

    def read_window_text(self, window: str = "", limit: int = 4000) -> str:
        auto = self._uia()
        root = auto.GetRootControl()
        if window:
            found = auto.WindowControl(searchDepth=1, Name=window)
            if not found.Exists(3):
                raise ElementNotFound(f"No window titled {window!r}.")
            root = found
        rows: list[str] = []
        for element in root.GetChildren():
            try:
                name = str(element.Name or "").strip()
                kind = str(getattr(element, "ControlTypeName", "") or "")
            except Exception:                                  # noqa: BLE001
                continue
            if name:
                rows.append(f"{kind}: {name}" if kind else name)
            if sum(len(row) for row in rows) > limit:
                break
        self.last_tier = TIER_TREE
        return "\n".join(rows)[:limit]

    # -- acting ------------------------------------------------------------
    def focus_window(self, window: str) -> str:
        auto = self._uia()
        found = auto.WindowControl(searchDepth=1, Name=window)
        if not found.Exists(3):
            raise ElementNotFound(f"No window titled {window!r}.")
        found.SetActive()
        found.SetTopmost(False)
        self.last_tier = TIER_TREE
        return f"Focused {window!r}."

    def invoke(self, element: Element) -> str:
        pattern = getattr(element.ref, "InvokePattern", None)
        if pattern is not None:
            pattern.Invoke()
            self.last_tier = TIER_TREE
            return f"Invoked {element.describe()}."
        pattern = getattr(element.ref, "SelectionItemPattern", None)
        if pattern is not None:
            pattern.Select()
            self.last_tier = TIER_TREE
            return f"Selected {element.describe()}."
        # Second tier: focus it and press Enter, which is what a person does.
        self.tier = TIER_KEYS
        element.ref.SetFocus()
        self._keys().press("enter")
        self.last_tier = TIER_KEYS
        return f"Pressed Enter on {element.describe()}."

    def set_value(self, element: Element, text: str) -> str:
        pattern = getattr(element.ref, "ValuePattern", None)
        if pattern is not None:
            pattern.SetValue(str(text))
            self.last_tier = TIER_TREE
            return f"Set {element.describe()}."
        # Second tier: focus, select all, paste through the clipboard.
        element.ref.SetFocus()
        self._board().copy(str(text))
        self._keys().hotkey("ctrl", "a")
        self._keys().hotkey("ctrl", "v")
        self.last_tier = TIER_KEYS
        return f"Pasted into {element.describe()}."

    def type_text(self, text: str) -> str:
        self._keys().write(str(text), interval=0.01)
        self.last_tier = TIER_KEYS
        return f"Typed {len(str(text))} characters."

    def send_keys(self, spec: str) -> str:
        keys = [part.strip() for part in str(spec).replace("+", " ").split() if part.strip()]
        if not keys:
            raise ValueError("No keys were named.")
        if len(keys) == 1:
            self._keys().press(keys[0])
        else:
            self._keys().hotkey(*keys)
        self.last_tier = TIER_KEYS
        return "Sent " + "+".join(keys) + "."

    def clipboard_write(self, text: str) -> str:
        self._board().copy(str(text))
        self.last_tier = TIER_KEYS
        return f"Copied {len(str(text))} characters."

    def clipboard_read(self) -> str:
        self.last_tier = TIER_KEYS
        return str(self._board().paste() or "")

    def click(self, x: int, y: int, double: bool = False) -> str:
        # Tier three, and it says so: a pixel click hits whatever is there now.
        self._pointer().click(int(x), int(y), clicks=2 if double else 1)
        self.tier = TIER_POINT
        self.last_tier = TIER_POINT
        return f"Clicked ({int(x)}, {int(y)})."


def launch_process(argv: Sequence[str], cwd: Optional[str] = None) -> int:
    """Start a real program with a fixed argument list. No shell, ever."""
    if not argv:
        raise ValueError("An empty command cannot be launched.")
    if IS_WINDOWS:
        process = subprocess.Popen(list(argv), cwd=cwd, close_fds=True,
                                   creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    else:
        process = subprocess.Popen(list(argv), cwd=cwd, close_fds=True)
    return int(process.pid)


def select_driver(**kwargs: Any) -> UiDriver:
    """The driver this machine gets. Never a pretend one."""
    if IS_WINDOWS:
        return WindowsUiDriver(**kwargs)
    return UnsupportedDriver()
