import json

import pytest

from app.intelligence import providers


def test_provider_routing():
    assert providers.choose_provider("Please debug this Python code") == "claude"
    assert providers.choose_provider("What is the capital of India?") == "gemini"


def test_no_keys_means_no_network(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(
        providers, "_post_json",
        lambda *args, **kwargs: pytest.fail("network must not be called"),
    )
    with pytest.raises(providers.ProviderNotConfigured):
        providers.ask_ai("Hello NOVA")


def test_gemini_uses_header_for_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    captured = {}

    def fake_post(url, headers, payload, timeout=35):
        captured["url"] = url
        captured["headers"] = headers
        captured["payload"] = payload
        return {"candidates": [{"content": {"parts": [{"text": "Hello, Sir."}]}}]}

    monkeypatch.setattr(providers, "_post_json", fake_post)
    assert providers.ask_gemini("Hello") == "Hello, Sir."
    assert captured["headers"]["x-goog-api-key"] == "test-key"
    assert "test-key" not in captured["url"]


def test_claude_request_uses_system_personality(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    captured = {}

    def fake_post(url, headers, payload, timeout=35):
        captured.update(payload)
        return {"content": [{"type": "text", "text": "Ready, Sir."}]}

    monkeypatch.setattr(providers, "_post_json", fake_post)
    assert providers.ask_claude("Hello") == "Ready, Sir."
    assert "Address the user as Sir" in captured["system"]
