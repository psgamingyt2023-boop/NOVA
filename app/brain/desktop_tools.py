"""Registered desktop capabilities for NOVABrain.

Every tool here wraps a primitive NOVA already ships in app/platform. Nothing new
is possible: the same app and folder allowlist, the same fixed diagnostic argv,
the same exact-title window matching, the same printable-ASCII typing limit. What
changes is that the reasoning loop can finally reach them, under the risk model it
already enforces.

Risk is the gate. READ_ONLY tools run without a prompt. Everything above it
returns as a pending approval, so the user says yes before anything moves.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable, Mapping

from app.brain.contracts import Risk, ToolSpec
from app.brain.orchestrator import ToolRegistry
from app.platform import desktop_automation, element_locator, windows_actions
from app.platform.command_policy import READ_ONLY_COMMANDS, run_read_only_diagnostic

MAX_TEXT_CHARS = 1000
MAX_TITLE_CHARS = 180
MAX_ADDRESS_CHARS = 2048
MAX_TARGET_CHARS = 80

# How long the pointer is given to be seen travelling to the target before the
# click lands. Long enough to follow with the eye, short enough not to be a wait.
POINTER_SETTLE_S = 0.34
_POINTER_HOOK: Callable[[str, int, int], Any] | None = None


def set_pointer_hook(hook: Callable[[str, int, int], Any] | None) -> None:
    """How the window shows NOVA's pointer. None falls back to a short wait.

    The hook is supplied by the UI because drawing is the UI's job: this module
    only knows that something on screen should travel to a point before a click
    lands there.
    """
    global _POINTER_HOOK
    _POINTER_HOOK = hook


def _point(caption: str, x: int, y: int) -> None:
    """Put NOVA's pointer on the target and let it be seen before the click."""
    hook = _POINTER_HOOK
    if hook is None:
        time.sleep(0.2)
        return
    try:
        hook(caption, int(x), int(y))
    except Exception:                                          # noqa: BLE001
        time.sleep(0.2)


def _required_text(args: Mapping[str, Any], key: str, limit: int) -> str:
    value = str(args.get(key, "") or "").strip()
    if not value:
        raise ValueError(f"'{key}' is required.")
    if len(value) > limit:
        raise ValueError(f"'{key}' is limited to {limit} characters.")
    return value


# -- validators -------------------------------------------------------------
def _validate_open_app(args: Mapping[str, Any]) -> Mapping[str, Any]:
    """A built-in Windows tool, a known folder, or an app he actually has installed.

    The installed apps are read from the Start Menu shortcuts, which is the same list
    the Start menu shows, so "open chrome" reaches Chrome and not a model's guess.
    Anything else is refused with the list, because opening the wrong program is
    worse than asking again.
    """
    target = _required_text(args, "target", 60).lower()
    allowed = set(windows_actions.APP_COMMANDS) | set(windows_actions.FOLDER_NAMES)
    if target in allowed:
        return {"target": target}
    try:
        from app.platform.app_index import resolve_app_or_program

        if resolve_app_or_program(target):
            return {"target": target}
    except Exception:                                          # noqa: BLE001
        pass
    raise ValueError(
        "That is not a built-in tool, a known folder, or an installed app. Built in: "
        + ", ".join(sorted(allowed))
    )


def _validate_open_website(args: Mapping[str, Any]) -> Mapping[str, Any]:
    address = _required_text(args, "address", MAX_ADDRESS_CHARS)
    return {"address": desktop_automation.normalize_website_address(address)}


def _validate_no_arguments(args: Mapping[str, Any]) -> Mapping[str, Any]:
    return {}


def _validate_focus(args: Mapping[str, Any]) -> Mapping[str, Any]:
    return {"title": _required_text(args, "title", MAX_TITLE_CHARS)}


def _validate_hotkey(args: Mapping[str, Any]) -> Mapping[str, Any]:
    name = re.sub(r"\s+", "", _required_text(args, "name", 40).lower())
    if name not in desktop_automation.SAFE_HOTKEYS:
        raise ValueError("Allowed shortcuts: " + ", ".join(sorted(desktop_automation.SAFE_HOTKEYS)))
    return {"name": name}


def _validate_type_text(args: Mapping[str, Any]) -> Mapping[str, Any]:
    text = str(args.get("text", "") or "")
    if not text.strip():
        raise ValueError("There is no text to type.")
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError(f"Typing is limited to {MAX_TEXT_CHARS} characters per action.")
    if any(ord(character) < 32 or ord(character) > 126 for character in text):
        raise ValueError("Typing supports printable ASCII characters only.")
    return {"text": text}


def _validate_click(args: Mapping[str, Any]) -> Mapping[str, Any]:
    try:
        x = int(args.get("x", 0))
        y = int(args.get("y", 0))
    except (TypeError, ValueError) as error:
        raise ValueError("Click coordinates must be whole numbers.") from error
    return {"x": x, "y": y, "double": bool(args.get("double", False))}


def _validate_screen_question(args: Mapping[str, Any]) -> Mapping[str, Any]:
    question = str(args.get("question", "") or "").strip()
    if len(question) > 300:
        raise ValueError("The question about the screen is limited to 300 characters.")
    return {"question": question}


def _validate_lookup(args: Mapping[str, Any]) -> Mapping[str, Any]:
    """A name to look for, and optionally the window to look in."""
    target = str(args.get("target", "") or "").strip()
    if len(target) > MAX_TARGET_CHARS:
        raise ValueError(f"A target name is limited to {MAX_TARGET_CHARS} characters.")
    window = str(args.get("window", "") or "").strip()
    if len(window) > MAX_TITLE_CHARS:
        raise ValueError("A window title is limited to 180 characters.")
    return {"target": target, "window": window}


def _validate_click_target(args: Mapping[str, Any]) -> Mapping[str, Any]:
    looked_up = _validate_lookup(args)
    if not looked_up["target"]:
        raise ValueError("Name the thing to click, for example 'Save'.")
    return {**looked_up, "double": bool(args.get("double", False))}


def _validate_diagnostic(args: Mapping[str, Any]) -> Mapping[str, Any]:
    command = " ".join(_required_text(args, "command", 60).lower().split())
    if command not in READ_ONLY_COMMANDS:
        raise ValueError("Allowed read-only diagnostics: " + ", ".join(READ_ONLY_COMMANDS))
    return {"command": command}


# -- handlers ---------------------------------------------------------------
def _open_app(target: str) -> str:
    """Open an app, then look for the window it should have created.

    "It opened" is a claim about the screen, so it is checked on the screen: the
    windows before, the windows after, and a sentence that says which of the two
    actually happened.
    """
    allowed = set(windows_actions.APP_COMMANDS) | set(windows_actions.FOLDER_NAMES)
    before = _window_titles()
    if target in allowed:
        sentence = windows_actions.open_allowed_target(target)
    else:
        from app.platform.windows_actions import open_app_by_name

        sentence = open_app_by_name(target)
        if not sentence:
            raise ValueError("That app is not installed, or its shortcut is not in the "
                             "Start Menu.")
    return sentence + " " + _did_a_window_appear(before)


def _window_titles(limit: int = 80) -> set[str]:
    try:
        return set(desktop_automation.list_visible_windows()[:limit])
    except Exception:                                          # noqa: BLE001
        return set()


def _did_a_window_appear(before: set[str], wait_s: float = 3.0) -> str:
    """Wait a moment for the window, because an app takes a second to draw one."""
    deadline = time.monotonic() + wait_s
    after = _window_titles()
    while time.monotonic() < deadline:
        if after - before:
            break
        time.sleep(0.25)
        after = _window_titles()
    new = sorted(after - before)
    if new:
        return "Its window is open: " + repr(new[0]) + "."
    if not before:
        return "I could not list the windows, so I cannot confirm it opened."
    return "No new window appeared, so it may not have opened."


def _open_website(address: str) -> str:
    return desktop_automation.open_website(address)


def _list_windows() -> list[str]:
    return desktop_automation.list_visible_windows()


def _focus_window(title: str) -> str:
    return desktop_automation.activate_window(title)


def _send_hotkey(name: str) -> str:
    return desktop_automation.send_hotkey(name)


def _type_text(text: str) -> str:
    return desktop_automation.type_into_active_window(text)


def _click(x: int, y: int, double: bool = False) -> str:
    return desktop_automation.click_screen(x, y, double)


def _read_screen(question: str = "") -> str:
    from app.intelligence import screen_reader

    result = screen_reader.read_screen(question)
    answer = str(result.get("answer", "")).strip()[:2000]
    note = str(result.get("note", "")).strip()
    return answer + ("\n(" + note + ")" if note else "")


def _diagnostic(command: str) -> str:
    return run_read_only_diagnostic(command)


def _find_on_screen(target: str = "", window: str = "") -> str:
    """Where a named control is, or what can be clicked at all.

    This is the look-before-you-click step: NOVA can ask what is on the screen
    instead of inventing a name, and a name that is not there is reported as not
    there rather than clicked at a guessed position.
    """
    if target:
        located = element_locator.locate(target, window=window)
        where = f" in {located.window}" if located.window else ""
        return located.describe() + where + "."
    names = element_locator.visible_names(window=window, limit=30)
    if not names:
        raise ValueError("Nothing on this screen publishes a name I can click. "
                         "The window may publish no structure, and its text was not readable.")
    return "Clickable here: " + ", ".join(names) + "."


def _click_target(target: str, window: str = "", double: bool = False) -> str:
    """Find the named control, show the pointer on it, click it, then check.

    The click lands on the control's own rectangle, never on a coordinate a model
    guessed. The pointer travels first, so the click is something he can see coming
    rather than something that happened off-screen. And the sentence afterwards is
    what the screen says, not what was intended: a click that changed nothing is
    reported as a click that changed nothing.
    """
    located = element_locator.wait_for(target, window=window)
    before = _screen_signature(located.window)
    x, y = located.centre
    _point("Clicking " + located.label(), x, y)
    sentence = desktop_automation.click_screen(x, y, double)
    after = _screen_signature(located.window)
    return sentence + f" That was {located.label()}. " + _did_it_change(before, after)


def _screen_signature(window: str = "", limit: int = 60) -> set[str]:
    """The names on screen, so a click can be checked instead of assumed.

    Cheap and read-only: it asks the accessibility tree what is there now. An empty
    set means the window publishes nothing, which is reported as "cannot tell"
    rather than as a success.
    """
    try:
        return set(element_locator.visible_names(window=window, limit=limit))
    except Exception:                                          # noqa: BLE001
        return set()


def _did_it_change(before: set[str], after: set[str]) -> str:
    if not before and not after:
        return "I cannot see this window's controls, so I cannot confirm it did anything."
    if before == after:
        return "The screen looks the same, so I cannot confirm it did anything."
    appeared = sorted(after - before)[:4]
    gone = sorted(before - after)[:4]
    parts = []
    if appeared:
        parts.append("now showing " + ", ".join(repr(name) for name in appeared))
    if gone:
        parts.append("no longer showing " + ", ".join(repr(name) for name in gone))
    return "The screen changed: " + "; ".join(parts) + "." if parts else "The screen changed."


# -- specs ------------------------------------------------------------------
DESKTOP_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="list_windows",
        description="List the titles of the visible windows on this PC.",
        risk=Risk.READ_ONLY,
        validate=_validate_no_arguments,
        handler=_list_windows,
        parameters={"type": "object", "properties": {}},
    ),
    ToolSpec(
        name="read_screen",
        description=("Read what is on the screen right now and say it in words. Use it "
                     "when he asks what is on his screen, what an error says, or what he "
                     "is looking at."),
        risk=Risk.READ_ONLY,
        validate=_validate_screen_question,
        handler=_read_screen,
        parameters={
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "What to look for on the screen. Leave empty for a summary.",
                }
            },
        },
    ),
    ToolSpec(
        name="system_diagnostic",
        description=("Run one fixed read-only Windows diagnostic and return its output. "
                     "Use it for questions about the machine itself."),
        risk=Risk.READ_ONLY,
        validate=_validate_diagnostic,
        handler=_diagnostic,
        parameters={
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "enum": list(READ_ONLY_COMMANDS),
                    "description": "One of the allowed read-only diagnostics.",
                }
            },
            "required": ["command"],
        },
    ),
    ToolSpec(
        name="open_app",
        description=("Open any app installed on this PC by the name he said, or a known "
                     "user folder. Plain names: chrome, spotify, notepad, downloads."),
        risk=Risk.REVERSIBLE,
        validate=_validate_open_app,
        handler=_open_app,
        parameters={
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "description": "The app or folder name, for example chrome or downloads.",
                }
            },
            "required": ["target"],
        },
    ),
    ToolSpec(
        name="open_website",
        description="Open one normal http or https address in the default browser.",
        risk=Risk.REVERSIBLE,
        validate=_validate_open_website,
        handler=_open_website,
        parameters={
            "type": "object",
            "properties": {"address": {"type": "string"}},
            "required": ["address"],
        },
    ),
    ToolSpec(
        name="focus_window",
        description=("Bring one visible window to the front. The title must match a "
                     "window from list_windows exactly."),
        risk=Risk.REVERSIBLE,
        validate=_validate_focus,
        handler=_focus_window,
        parameters={
            "type": "object",
            "properties": {"title": {"type": "string"}},
            "required": ["title"],
        },
    ),
    ToolSpec(
        name="send_hotkey",
        description="Send one shortcut from NOVA's approved list to the active window.",
        risk=Risk.SENSITIVE,
        validate=_validate_hotkey,
        handler=_send_hotkey,
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "enum": sorted(desktop_automation.SAFE_HOTKEYS)}
            },
            "required": ["name"],
        },
    ),
    ToolSpec(
        name="type_text",
        description=("Type printable ASCII into whatever window is focused. The user "
                     "must approve this, because keystrokes can reach anything."),
        risk=Risk.SENSITIVE,
        validate=_validate_type_text,
        handler=_type_text,
        parameters={
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    ),
    ToolSpec(
        name="click_screen",
        description="Click one screen coordinate in the active desktop.",
        risk=Risk.SENSITIVE,
        validate=_validate_click,
        handler=_click,
        parameters={
            "type": "object",
            "properties": {
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "double": {"type": "boolean"},
            },
            "required": ["x", "y"],
        },
    ),
    ToolSpec(
        name="find_on_screen",
        description=(
            "Look before clicking. Given a control name, says where it is; with no "
            "name, lists what can be clicked on the screen right now. Use this "
            "instead of guessing a name or a position."),
        risk=Risk.READ_ONLY,
        validate=_validate_lookup,
        handler=_find_on_screen,
        parameters={
            "type": "object",
            "properties": {
                "target": {"type": "string",
                           "description": "The control's visible label, such as 'Save'."},
                "window": {"type": "string",
                           "description": "Optional window title to look inside."},
            },
        },
    ),
    ToolSpec(
        name="click_target",
        description=(
            "Click a named control, such as 'Save' or 'New tab'. NOVA finds it on "
            "screen, shows the pointer on it, then clicks. Prefer this over "
            "click_screen: it cannot land on the wrong pixel because it does not "
            "take a pixel."),
        risk=Risk.SENSITIVE,
        validate=_validate_click_target,
        handler=_click_target,
        parameters={
            "type": "object",
            "properties": {
                "target": {"type": "string",
                           "description": "The control's visible label, such as 'Save'."},
                "window": {"type": "string",
                           "description": "Optional window title to click inside."},
                "double": {"type": "boolean"},
            },
            "required": ["target"],
        },
    ),
)


def build_desktop_registry(registry: ToolRegistry | None = None,
                           include_actions: bool = True) -> ToolRegistry:
    """Register the desktop tools.

    include_actions=False registers only the READ_ONLY tools, which is what the
    chat path uses until the approval round is wired into the chat window. The
    desktop task tab already performs reviewed actions with its own approval.
    """
    registry = registry or ToolRegistry()
    for spec in DESKTOP_TOOLS:
        if not include_actions and spec.risk is not Risk.READ_ONLY:
            continue
        registry.register(spec)
    return registry
