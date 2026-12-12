"""The free-tier alternates must build the exact request each provider expects."""
import pytest

import app.intelligence.providers as providers


def test_provider_status_reports_free_alternates(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-test")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    status = providers.provider_status()
    assert status["groq_configured"] is True
    assert status["openrouter_configured"] is False
    assert status["openrouter_model_configured"] is False


def test_groq_request_shape(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-test")
    captured = {}

    def fake_post(url, headers, payload, timeout=35):
        captured.update(url=url, headers=headers, payload=payload)
        return {"choices": [{"message": {"content": "Hello, Sir."}}]}

    monkeypatch.setattr(providers, "_post_json", fake_post)
    answer = providers.ask_groq("Hello")

    assert answer == "Hello, Sir."
    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer groq-test"
    assert captured["payload"]["model"] == "openai/gpt-oss-120b"
    assert captured["payload"]["messages"][0]["role"] == "system"


def test_groq_model_candidates_honour_overrides(monkeypatch):
    monkeypatch.setenv("NOVA_GROQ_MODEL", "custom/model")
    monkeypatch.setenv("NOVA_GROQ_FALLBACK_MODELS", "a/one, b/two")
    assert providers.groq_model_candidates() == ["custom/model", "a/one", "b/two"]


def test_openrouter_requires_an_explicit_free_model(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test")
    monkeypatch.delenv("NOVA_OPENROUTER_MODEL", raising=False)
    with pytest.raises(providers.ProviderNotConfigured) as error:
        providers.ask_openrouter("Hello")
    assert "NOVA_OPENROUTER_MODEL" in str(error.value)


def test_openrouter_request_shape(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test")
    monkeypatch.setenv("NOVA_OPENROUTER_MODEL", "example/model:free")
    captured = {}

    def fake_post(url, headers, payload, timeout=35):
        captured.update(url=url, headers=headers, payload=payload)
        return {"choices": [{"message": {"content": "Certainly, Sir."}}]}

    monkeypatch.setattr(providers, "_post_json", fake_post)
    answer = providers.ask_openrouter("Hello")

    assert answer == "Certainly, Sir."
    assert captured["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer or-test"
    assert captured["payload"]["model"] == "example/model:free"


def test_ask_ai_falls_through_to_groq(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("NOVA_CLOUD_URL", raising=False)
    monkeypatch.setattr(providers, "ollama_status",
                        lambda: {"available": False, "model_available": False,
                                 "model": "none"})
    monkeypatch.setattr(providers, "ask_groq",
                        lambda prompt, history=None, model=None: "From Groq, Sir.")
    provider, answer = providers.ask_ai("What is the weather like?")
    assert provider == "groq"
    assert answer == "From Groq, Sir."


def test_missing_keys_raise_a_setup_error_not_a_crash(monkeypatch):
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY",
                 "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "NOVA_CLOUD_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(providers, "ollama_status",
                        lambda: {"available": False, "model_available": False,
                                 "model": "none"})
    with pytest.raises(providers.ProviderNotConfigured):
        providers.ask_ai("Hello there")
