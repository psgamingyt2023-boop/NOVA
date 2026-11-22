import pytest

from app.platform import desktop_automation as automation


def test_open_website_adds_https_and_opens_browser(monkeypatch):
    opened = []
    monkeypatch.setattr(automation.webbrowser, "open", lambda url, new=0: opened.append((url, new)))
    result = automation.open_website("example.com")
    assert opened == [("https://example.com", 2)]
    assert "example.com" in result


@pytest.mark.parametrize("address", [
    "javascript:alert(1)",
    "file:///C:/Windows/win.ini",
    "https://user:password@example.com",
    "not a valid url",
    "https://bad host.example",
    "https://example.com:99999",
    "https://",
])
def test_open_website_rejects_non_web_or_credential_urls(address):
    with pytest.raises(ValueError):
        automation.open_website(address)


def test_hotkey_is_restricted_and_normalizes_spaces(monkeypatch):
    calls = []
    class FakeAutomation:
        def hotkey(self, *keys):
            calls.append(keys)
    monkeypatch.setattr(automation, "_pyautogui", lambda: FakeAutomation())
    automation.send_hotkey(" CTRL + SHIFT + ESC ")
    assert calls == [("ctrl", "shift", "esc")]
    with pytest.raises(ValueError):
        automation.send_hotkey("ctrl+alt+delete")


def test_type_text_has_a_length_limit():
    with pytest.raises(ValueError):
        automation.type_into_active_window("x" * (automation.MAX_TYPED_CHARS + 1))


def test_click_rejects_coordinates_outside_screen(monkeypatch):
    class FakeAutomation:
        def size(self):
            return (1200, 800)
        def click(self, **kwargs):
            raise AssertionError("out-of-range click must not be sent")
    monkeypatch.setattr(automation, "_pyautogui", lambda: FakeAutomation())
    with pytest.raises(ValueError):
        automation.click_screen(1200, 800)



def test_parse_automation_commands_is_explicit_and_bounded():
    assert automation.parse_automation_command("open website example.com") == (
        "open_website", {"address": "example.com"}
    )
    assert automation.parse_automation_command("show open windows") == (
        "list_windows", {}
    )
    assert automation.parse_automation_command('focus window "NOVA"') == (
        "focus_window", {"title": "NOVA"}
    )
    assert automation.parse_automation_command("delete all files") is None
    assert automation.parse_automation_command("run powershell whoami") is None
