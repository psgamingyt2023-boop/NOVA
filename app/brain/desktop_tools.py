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
from typing import Any, Mapping

from app.brain.contracts import Risk, ToolSpec
from app.brain.orchestrator import ToolRegistry
from app.platform import desktop_automation, windows_actions
from app.platform.command_policy import READ_ONLY_COMMANDS, run_read_only_diagnostic

MAX_TEXT_CHARS = 1000
MAX_TITLE_CHARS = 180
MAX_ADDRESS_CHARS = 2048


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
        from app.platform.app_index import resolve_app

        if resolve_app(target):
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


def _validate_diagnostic(args: Mapping[str, Any]) -> Mapping[str, Any]:
    command = " ".join(_required_text(args, "command", 60).lower().split())
    if command not in READ_ONLY_COMMANDS:
        raise ValueError("Allowed read-only diagnostics: " + ", ".join(READ_ONLY_COMMANDS))
    return {"command": command}


# -- handlers ---------------------------------------------------------------
def _open_app(target: str) -> str:
    allowed = set(windows_actions.APP_COMMANDS) | set(windows_actions.FOLDER_NAMES)
    if target in allowed:
        return windows_actions.open_allowed_target(target)
    from app.platform.windows_actions import open_app_by_name

    sentence = open_app_by_name(target)
    if not sentence:
        raise ValueError("That app is not installed, or its shortcut is not in the "
                         "Start Menu.")
    return sentence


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
