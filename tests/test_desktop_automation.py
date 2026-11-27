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
