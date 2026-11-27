"""Registered desktop actions exposed to NOVA's structured agent planner.

Keep this registry intentionally small. Never add a generic shell, script,
arbitrary file path, or unrestricted keyboard/mouse action here.
"""
from app.platform.windows_actions import open_allowed_target
from app.platform.desktop_automation import (
    list_visible_windows, activate_window, open_website,
    type_into_active_window, send_hotkey,
)
from app.platform.command_policy import run_read_only_diagnostic


def build_action_registry(
    open_target=open_allowed_target,
    get_windows=list_visible_windows,
    focus_window=activate_window,
    visit_website=open_website,
    type_text=type_into_active_window,
    press_hotkey=send_hotkey,
):
    """Return the exact action-name to callable mapping accepted by AgentExecutor."""
    return {
        "open_app": lambda target: open_target(target),
        "open_website": lambda address: visit_website(address),
        "type_text": lambda text: type_text(text),
        "send_hotkey": lambda shortcut: press_hotkey(shortcut),
        "list_windows": lambda: get_windows(),
        "focus_window": lambda title: focus_window(title),
        "run_diagnostic": lambda command: run_read_only_diagnostic(command),
    }
