from app.agent.actions import build_action_registry


def test_registry_exposes_only_registered_reviewable_desktop_actions():
    registry = build_action_registry(
        open_target=lambda target: f"opened:{target}",
        get_windows=lambda: ["Notepad"],
        focus_window=lambda title: f"focused:{title}",
        visit_website=lambda address: f"visited:{address}",
        type_text=lambda text: f"typed:{text}",
        press_hotkey=lambda shortcut: f"hotkey:{shortcut}",
    )
    assert set(registry) == {"open_app", "open_website", "type_text", "send_hotkey", "list_windows", "focus_window", "run_diagnostic"}
    assert registry["open_app"](target="notepad") == "opened:notepad"
    assert registry["open_website"](address="https://example.com") == "visited:https://example.com"
    assert registry["type_text"](text="hello") == "typed:hello"
    assert registry["send_hotkey"](shortcut="ctrl+s") == "hotkey:ctrl+s"
    assert registry["list_windows"]() == ["Notepad"]
    assert registry["focus_window"](title="Notepad") == "focused:Notepad"


def test_registry_has_no_shell_or_arbitrary_command_handler():
    registry = build_action_registry(
        open_target=lambda target: None,
        get_windows=lambda: [],
        focus_window=lambda title: None,
    )
    assert "run_shell" not in registry
    assert "execute_command" not in registry
