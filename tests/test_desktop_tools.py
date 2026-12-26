"""Desktop tools must expose the existing primitives without adding new powers."""
import pytest

from app.brain.contracts import Risk
from app.brain.desktop_tools import DESKTOP_TOOLS, build_desktop_registry
from app.platform.command_policy import READ_ONLY_COMMANDS


def test_every_tool_declares_a_risk_and_a_schema():
    registry = build_desktop_registry()
    schemas = registry.schemas()
    assert len(schemas) == len(DESKTOP_TOOLS)
    for spec in DESKTOP_TOOLS:
        assert isinstance(spec.risk, Risk)
        assert spec.parameters and spec.parameters["type"] == "object"


def test_chat_registry_is_read_only_only():
    names = [spec["name"] for spec in build_desktop_registry(include_actions=False).schemas()]
    assert names == ["list_windows", "read_screen", "system_diagnostic", "find_on_screen"]
    for name in names:
        spec = next(item for item in DESKTOP_TOOLS if item.name == name)
        assert spec.risk is Risk.READ_ONLY


def test_open_app_refuses_anything_outside_the_allowlist():
    spec = next(item for item in DESKTOP_TOOLS if item.name == "open_app")
    with pytest.raises(ValueError):
        spec.validate({"target": "cmd.exe"})
    with pytest.raises(ValueError):
        spec.validate({"target": "powershell -c whoami"})
    assert spec.validate({"target": "Calculator"}) == {"target": "calculator"}


def test_open_website_validates_the_address():
    spec = next(item for item in DESKTOP_TOOLS if item.name == "open_website")
    assert spec.validate({"address": "example.com"}) == {"address": "https://example.com"}
    with pytest.raises(ValueError):
        spec.validate({"address": "javascript:alert(1)"})
    with pytest.raises(ValueError):
        spec.validate({"address": "https://user:pass@example.com"})


def test_hotkey_is_limited_to_the_approved_list():
    spec = next(item for item in DESKTOP_TOOLS if item.name == "send_hotkey")
    assert spec.validate({"name": "Ctrl + C"}) == {"name": "ctrl+c"}
    with pytest.raises(ValueError):
        spec.validate({"name": "ctrl+alt+delete"})


def test_typing_refuses_non_printable_input():
    spec = next(item for item in DESKTOP_TOOLS if item.name == "type_text")
    assert spec.validate({"text": "hello"}) == {"text": "hello"}
    with pytest.raises(ValueError):
        spec.validate({"text": "rm -rf\n"})
    with pytest.raises(ValueError):
        spec.validate({"text": "\u0928\u092e\u0938\u094d\u0924\u0947"})
    with pytest.raises(ValueError):
        spec.validate({"text": "x" * 1001})


def test_diagnostic_is_limited_to_fixed_read_only_commands():
    spec = next(item for item in DESKTOP_TOOLS if item.name == "system_diagnostic")
    assert spec.validate({"command": "IPConfig /ALL"}) == {"command": "ipconfig /all"}
    for command in ("format C:", "del /s C:\\Users", "powershell -c whoami"):
        with pytest.raises(ValueError):
            spec.validate({"command": command})
    assert set(READ_ONLY_COMMANDS) == {
        "whoami", "hostname", "systeminfo", "ipconfig", "ipconfig /all",
        "tasklist", "driverquery",
    }


def test_handlers_call_the_existing_primitives(monkeypatch):
    from app.platform import desktop_automation, windows_actions
    from app.brain import desktop_tools

    def open_target(target):
        windows["opened"] = True
        return f"opened {target}"

    monkeypatch.setattr(windows_actions, "open_allowed_target", open_target)
    # The window list grows when the app opens, so the claim can be checked on screen.
    windows = {"before": ["NOVA"]}
    monkeypatch.setattr(desktop_automation, "list_visible_windows",
                        lambda: ["Notepad"] if windows.get("opened") else ["NOVA"])
    monkeypatch.setattr(desktop_automation, "activate_window", lambda title: f"focused {title}")
    monkeypatch.setattr(desktop_automation, "send_hotkey", lambda name: f"sent {name}")
    monkeypatch.setattr(desktop_automation, "type_into_active_window", lambda text: f"typed {text}")
    monkeypatch.setattr(desktop_automation, "click_screen", lambda x, y, double=False: f"clicked {x},{y}")
    monkeypatch.setattr(desktop_tools, "run_read_only_diagnostic", lambda command: f"ran {command}")

    by_name = {spec.name: spec for spec in DESKTOP_TOOLS}
    opened = by_name["open_app"].handler(target="notepad")
    assert opened.startswith("opened notepad")
    assert "Its window is open" in opened
    assert by_name["list_windows"].handler() == ["Notepad"]
    assert by_name["focus_window"].handler(title="Notepad") == "focused Notepad"
    assert by_name["send_hotkey"].handler(name="ctrl+c") == "sent ctrl+c"
    assert by_name["type_text"].handler(text="hi") == "typed hi"
    assert by_name["click_screen"].handler(x=10, y=20) == "clicked 10,20"
    assert by_name["system_diagnostic"].handler(command="tasklist") == "ran tasklist"
