import pytest

from app.platform import desktop_automation


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("example.com", "https://example.com"),
        ("https://example.com/path", "https://example.com/path"),
        ("http://example.com", "http://example.com"),
    ],
)
def test_normalize_website_address_accepts_http_addresses(address, expected):
    assert desktop_automation.normalize_website_address(address) == expected


@pytest.mark.parametrize(
    "address",
    [
        "",
        "javascript:alert(1)",
        "file:///C:/Windows/win.ini",
        "https://user:password@example.com",
        "https://example.com:99999",
        "https://example.com/some path",
    ],
)
def test_normalize_website_address_rejects_unsafe_or_malformed_addresses(address):
    with pytest.raises(ValueError):
        desktop_automation.normalize_website_address(address)


def test_open_website_uses_default_browser_only_after_validation(monkeypatch):
    opened = []
    monkeypatch.setattr(desktop_automation.webbrowser, "open", lambda url, new: opened.append((url, new)))
    result = desktop_automation.open_website("example.com")
    assert opened == [("https://example.com", 2)]
    assert result == "Opening example.com in your default browser."


def test_open_website_does_not_open_invalid_address(monkeypatch):
    opened = []
    monkeypatch.setattr(desktop_automation.webbrowser, "open", lambda *args, **kwargs: opened.append(args))
    with pytest.raises(ValueError):
        desktop_automation.open_website("javascript:alert(1)")
    assert opened == []


def test_agent_text_entry_rejects_non_ascii_and_control_characters_before_input(monkeypatch):
    called = []
    monkeypatch.setattr(desktop_automation, "_pyautogui", lambda: called.append(True))
    for value in ("line1" + chr(10) + "line2", "café", " "):
        with pytest.raises(ValueError):
            desktop_automation.type_into_active_window(value)
    assert called == []


def test_agent_text_entry_is_bounded_before_input(monkeypatch):
    called = []
    monkeypatch.setattr(desktop_automation, "_pyautogui", lambda: called.append(True))
    with pytest.raises(ValueError, match="1,000"):
        desktop_automation.type_into_active_window("x" * 1001)
    assert called == []


def test_agent_text_entry_types_only_after_validating(monkeypatch):
    class FakeAutomation:
        def __init__(self):
            self.typed = []

        def write(self, value, interval):
            self.typed.append((value, interval))

    fake = FakeAutomation()
    monkeypatch.setattr(desktop_automation, "_pyautogui", lambda: fake)
    result = desktop_automation.type_into_active_window("hello NOVA")
    assert fake.typed == [("hello NOVA", 0.005)]
    assert "10 characters" in result


def test_send_hotkey_rejects_unknown_shortcuts_before_input(monkeypatch):
    called = []
    monkeypatch.setattr(desktop_automation, "_pyautogui", lambda: called.append(True))
    with pytest.raises(ValueError):
        desktop_automation.send_hotkey("ctrl+alt+delete")
    assert called == []


def test_send_hotkey_uses_only_the_allowlisted_key_sequence(monkeypatch):
    class FakeAutomation:
        def __init__(self):
            self.pressed = []

        def hotkey(self, *keys):
            self.pressed.append(keys)

    fake = FakeAutomation()
    monkeypatch.setattr(desktop_automation, "_pyautogui", lambda: fake)
    result = desktop_automation.send_hotkey(" Ctrl + S ")
    assert fake.pressed == [("ctrl", "s")]
    assert "ctrl+s" in result
