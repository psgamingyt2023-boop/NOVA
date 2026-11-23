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


def test_ollama_is_preferred_without_api_keys(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(
        providers, "ollama_status",
        lambda: {"available": True, "model_available": True, "model": "qwen2.5:3b"},
    )
    monkeypatch.setattr(providers, "ask_ollama", lambda prompt, history=None: "Local answer, Sir.")
    assert providers.ask_ai("Explain this") == ("ollama", "Local answer, Sir.")


def test_ollama_status_is_reported(monkeypatch):
    monkeypatch.setattr(
        providers, "ollama_status",
        lambda: {"available": True, "model_available": True, "model": "qwen2.5:3b"},
    )
    status = providers.provider_status()
    assert status["ollama_available"] is True
    assert status["ollama_model_available"] is True
    assert status["ollama_model"] == "qwen2.5:3b"



def test_cloud_stream_client_uses_bearer_token_and_collects_sse(monkeypatch):
    monkeypatch.setenv("NOVA_CLOUD_URL", "https://nova.example.test")
    monkeypatch.setenv("NOVA_CLOUD_ACCESS_TOKEN", "x" * 48)
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def __iter__(self):
            return iter([
                b"event: delta\n",
                b'data: {"text":"Hello"}\n',
                b"\n",
                b"event: delta\n",
                b'data: {"text":", Sir."}\n',
                b"\n",
                b"event: done\n",
                b"data: {}\n",
            ])

    def fake_urlopen(request, timeout=0):
        captured["url"] = request.full_url
        captured["authorization"] = request.get_header("Authorization")
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)
    assert providers.ask_cloud("Hi") == "Hello, Sir."
    assert captured["url"] == "https://nova.example.test/v1/chat"
    assert captured["authorization"] == "Bearer " + ("x" * 48)
    assert captured["timeout"] == 150


def test_cloud_is_preferred_over_local_model(monkeypatch):
    monkeypatch.setenv("NOVA_CLOUD_URL", "https://nova.example.test")
    monkeypatch.setenv("NOVA_CLOUD_ACCESS_TOKEN", "x" * 48)
    monkeypatch.setattr(providers, "ask_cloud", lambda prompt, history=None: "Cloud answer, Sir.")
    monkeypatch.setattr(
        providers, "ollama_status",
        lambda: pytest.fail("local model should not be checked when cloud is configured"),
    )
    assert providers.ask_ai("Explain this") == ("nova-cloud", "Cloud answer, Sir.")


def test_cloud_client_rejects_remote_http(monkeypatch):
    monkeypatch.setenv("NOVA_CLOUD_URL", "http://nova.example.test")
    monkeypatch.setenv("NOVA_CLOUD_ACCESS_TOKEN", "x" * 48)
    monkeypatch.setattr(
        providers, "urlopen",
        lambda *args, **kwargs: pytest.fail("insecure remote URL must be rejected before network"),
    )
    with pytest.raises(providers.ProviderRequestError):
        providers.ask_cloud("Hello")


def test_provider_status_does_not_probe_local_model_when_cloud_is_configured(monkeypatch):
    monkeypatch.setenv("NOVA_CLOUD_URL", "https://nova.example.test")
    monkeypatch.setenv("NOVA_CLOUD_ACCESS_TOKEN", "x" * 48)
    monkeypatch.setattr(
        providers, "ollama_status",
        lambda: pytest.fail("cloud-first status must not probe a local model"),
    )
    status = providers.provider_status()
    assert status["cloud_configured"] is True
    assert status["ollama_available"] is False
    assert status["ollama_model_available"] is False
