import json

import pytest

from app.intelligence import providers


def test_provider_routing_is_free_first_by_default(monkeypatch):
    monkeypatch.delenv("NOVA_ALLOW_PAID_PROVIDERS", raising=False)
    assert providers.choose_provider("Please debug this Python code") == "gemini"
    assert providers.choose_provider("What is the capital of India?") == "gemini"


def test_provider_routing_can_use_paid_specialist_only_when_explicitly_enabled(monkeypatch):
    monkeypatch.setenv("NOVA_ALLOW_PAID_PROVIDERS", "true")
    monkeypatch.setattr(providers, "get_secret", lambda name: "configured" if name == "ANTHROPIC_API_KEY" else None)
    assert providers.choose_provider("Please debug this Python code") == "claude"
    assert providers.choose_provider("What is the capital of India?") == "gemini"


def test_gemini_model_fallback_chain_is_configurable(monkeypatch):
    monkeypatch.delenv("NOVA_GEMINI_MODEL", raising=False)
    monkeypatch.delenv("NOVA_GEMINI_FALLBACK_MODELS", raising=False)
    assert providers.gemini_model_candidates("build an app")[0] == "gemini-3.8-flash"
    monkeypatch.setenv("NOVA_GEMINI_MODEL", "my-primary-model")
    monkeypatch.setenv("NOVA_GEMINI_FALLBACK_MODELS", "backup-a,backup-b")
    assert providers.gemini_model_candidates() == [
        "my-primary-model", "backup-a", "backup-b"
    ]


def test_no_keys_and_no_local_model_never_call_cloud(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("NOVA_CLOUD_URL", raising=False)
    monkeypatch.delenv("NOVA_CLOUD_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(
        providers, "ollama_status",
        lambda: {"available": False, "model_available": False, "model": providers.DEFAULT_OLLAMA_MODEL},
    )
    monkeypatch.setattr(
        providers, "_post_json",
        lambda *args, **kwargs: pytest.fail("cloud network must not be called"),
    )
    with pytest.raises(providers.ProviderNotConfigured, match="Install the free Ollama"):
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


def test_local_brain_is_primary_and_needs_no_api_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("NOVA_CLOUD_URL", raising=False)
    monkeypatch.delenv("NOVA_CLOUD_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(
        providers, "ollama_status",
        lambda: {"available": True, "model_available": True, "model": "qwen3.5:4b"},
    )
    monkeypatch.setattr(providers, "ask_ollama", lambda prompt, history=None: "Local Qwen answer")
    monkeypatch.setattr(
        providers, "ask_cloud",
        lambda *args, **kwargs: pytest.fail("local model must be preferred"),
    )
    assert providers.ask_ai("Explain this") == ("ollama", "Local Qwen answer")


def test_local_provider_status_reports_real_ollama_state(monkeypatch):
    monkeypatch.setattr(
        providers, "ollama_status",
        lambda: {"available": True, "model_available": True, "model": "qwen3.5:4b"},
    )
    status = providers.provider_status()
    assert status["ollama_available"] is True
    assert status["ollama_model_available"] is True
    assert status["ollama_model"] == "qwen3.5:4b"


def test_ollama_model_tag_requires_exact_variant(monkeypatch):
    monkeypatch.setattr(
        providers, "_get_json",
        lambda url: {"models": [{"name": "qwen3.5:2b"}]},
    )
    assert providers.ollama_status()["available"] is True
    assert providers.ollama_status()["model_available"] is False
    monkeypatch.setattr(
        providers, "_get_json",
        lambda url: {"models": [{"name": "qwen3.5:4b"}]},
    )
    assert providers.ollama_status()["model_available"] is True


def test_ollama_chat_payload_uses_local_qwen_settings(monkeypatch):
    monkeypatch.setattr(
        providers, "ollama_status",
        lambda: {"available": True, "model_available": True, "model": "qwen3.5:4b"},
    )
    captured = {}
    def fake_post(url, headers, payload, timeout=35):
        captured.update({"url": url, "headers": headers, "payload": payload, "timeout": timeout})
        return {"message": {"content": "Reviewed local answer"}}
    monkeypatch.setattr(providers, "_post_json", fake_post)
    answer = providers.ask_ollama(
        "NOVA SPECIALIST ROLE: CODING\\nDebug this project",
        history=[{"role": "user", "content": "Earlier context"}],
    )
    assert answer == "Reviewed local answer"
    assert captured["url"] == "http://127.0.0.1:11434/api/chat"
    assert captured["payload"]["model"] == "qwen3.5:4b"
    assert captured["payload"]["stream"] is False
    assert captured["payload"]["keep_alive"] == "5m"
    assert captured["payload"]["think"] == "low"
    assert captured["payload"]["options"]["num_ctx"] == 8192
    assert captured["payload"]["options"]["num_predict"] == 4096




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


def test_cloud_is_fallback_when_local_model_is_not_installed(monkeypatch):
    monkeypatch.setenv("NOVA_CLOUD_URL", "https://nova.example.test")
    monkeypatch.setenv("NOVA_CLOUD_ACCESS_TOKEN", "x" * 48)
    monkeypatch.setattr(providers, "ask_cloud", lambda prompt, history=None: "Cloud answer, Sir.")
    monkeypatch.setattr(
        providers, "ollama_status",
        lambda: {"available": True, "model_available": False, "model": "qwen3.5:4b"},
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


def test_provider_status_reports_cloud_and_local_independently(monkeypatch):
    monkeypatch.setenv("NOVA_CLOUD_URL", "https://nova.example.test")
    monkeypatch.setenv("NOVA_CLOUD_ACCESS_TOKEN", "x" * 48)
    monkeypatch.setattr(
        providers, "ollama_status",
        lambda: {"available": True, "model_available": False, "model": "qwen3.5:4b"},
    )
    status = providers.provider_status()
    assert status["cloud_configured"] is True
    assert status["ollama_available"] is True
    assert status["ollama_model_available"] is False



def test_provider_router_falls_back_when_preferred_model_fails(monkeypatch):
    monkeypatch.setattr(providers, "ollama_status", lambda: {"available": False, "model_available": False, "model": providers.DEFAULT_OLLAMA_MODEL})
    monkeypatch.delenv("NOVA_CLOUD_URL", raising=False)
    monkeypatch.delenv("NOVA_CLOUD_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-claude")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
    monkeypatch.setenv("NOVA_ALLOW_PAID_PROVIDERS", "true")

    def fail_claude(prompt, history=None, model=None):
        raise providers.ProviderRequestError("Claude is temporarily unavailable")

    monkeypatch.setattr(providers, "ask_claude", fail_claude)
    monkeypatch.setattr(providers, "ask_gemini", lambda prompt, history=None, model=None: "Fallback answer")
    assert providers.ask_ai("Please debug this Python code") == ("gemini", "Fallback answer")


def test_provider_router_falls_back_from_cloud_gateway(monkeypatch):
    monkeypatch.setattr(providers, "ollama_status", lambda: {"available": False, "model_available": False, "model": providers.DEFAULT_OLLAMA_MODEL})
    monkeypatch.setenv("NOVA_CLOUD_URL", "https://nova.example.test")
    monkeypatch.setenv("NOVA_CLOUD_ACCESS_TOKEN", "x" * 48)
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    def fail_cloud(prompt, history=None):
        raise providers.ProviderRequestError("Gateway unavailable")

    monkeypatch.setattr(providers, "ask_cloud", fail_cloud)
    monkeypatch.setattr(providers, "ask_gemini", lambda prompt, history=None, model=None: "Gemini fallback")
    assert providers.ask_ai("What is the capital of India?") == ("gemini", "Gemini fallback")



def test_provider_router_tries_free_gemini_fallback_models(monkeypatch):
    monkeypatch.setattr(providers, "ollama_status", lambda: {"available": False, "model_available": False, "model": providers.DEFAULT_OLLAMA_MODEL})
    monkeypatch.delenv("NOVA_CLOUD_URL", raising=False)
    monkeypatch.delenv("NOVA_CLOUD_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
    monkeypatch.delenv("NOVA_GEMINI_MODEL", raising=False)
    monkeypatch.delenv("NOVA_GEMINI_FALLBACK_MODELS", raising=False)
    attempts = []

    def fake_gemini(prompt, history=None, model=None):
        attempts.append(model)
        if model != "gemini-3.6-flash":
            raise providers.ProviderRequestError("model unavailable")
        return "Fallback model response"

    monkeypatch.setattr(providers, "ask_gemini", fake_gemini)
    assert providers.ask_ai("Explain this topic") == ("gemini", "Fallback model response")
    assert attempts[:2] == ["gemini-3.8-flash", "gemini-3.6-flash"]


def test_coding_ensemble_uses_second_model_review_and_synthesis(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("NOVA_CODE_REVIEW_ENABLED", "true")
    calls = []

    def fake_inference(prompt, history=None):
        calls.append(prompt)
        if len(calls) == 1:
            return "gemini", "Initial implementation"
        return "gemini", "Improved implementation"

    def fake_gemini(prompt, history=None, model=None):
        assert model == "gemini-3.7-flash"
        assert "Initial implementation" in prompt
        return "Independent review: add error handling"

    monkeypatch.setattr(providers, "ask_gemini", fake_gemini)
    provider, answer = providers.ask_coding_ensemble(
        "Build a reliable Python app", inference=fake_inference
    )
    assert provider == "gemini"
    assert answer == "Improved implementation"
    assert len(calls) == 2
    assert "add error handling" in calls[1]


def test_coding_ensemble_falls_back_to_primary_when_no_review_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(
        providers, "get_secret",
        lambda name: None,
    )
    called = []
    def fake_inference(prompt, history=None):
        called.append(prompt)
        return "primary", "Usable first answer"
    assert providers.ask_coding_ensemble(
        "Build an app", inference=fake_inference
    ) == ("primary", "Usable first answer")
    assert len(called) == 1



def test_firebase_session_marks_cloud_as_configured(monkeypatch):
    monkeypatch.setenv("NOVA_CLOUD_URL", "https://nova.example.test")
    monkeypatch.delenv("NOVA_CLOUD_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(
        providers, "get_secret",
        lambda name: {
            "FIREBASE_WEB_API_KEY": "firebase-web-key",
            "FIREBASE_REFRESH_TOKEN": "firebase-refresh-token",
        }.get(name),
    )
    status = providers.provider_status()
    assert status["cloud_configured"] is True


def test_cloud_chat_uses_firebase_id_token(monkeypatch):
    monkeypatch.setattr(providers, "ollama_status", lambda: {"available": False, "model_available": False, "model": providers.DEFAULT_OLLAMA_MODEL})
    monkeypatch.setenv("NOVA_CLOUD_URL", "https://nova.example.test")
    monkeypatch.delenv("NOVA_CLOUD_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(
        providers, "get_secret",
        lambda name: "configured" if name in {
            "FIREBASE_WEB_API_KEY", "FIREBASE_REFRESH_TOKEN"
        } else None,
    )
    monkeypatch.setattr(
        "app.core.firebase_auth.get_firebase_id_token",
        lambda: "firebase-id-token",
    )
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def __iter__(self):
            return iter([
                b"event: delta\n",
                b'data: {"text":"Firebase authenticated"}\n',
                b"\n",
                b"event: done\n",
                b"data: {}\n",
            ])

    def fake_urlopen(request, timeout=0):
        captured["authorization"] = request.get_header("Authorization")
        return FakeResponse()

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)
    assert providers.ask_ai("Explain this") == (
        "nova-cloud", "Firebase authenticated"
    )
    assert captured["authorization"] == "Bearer firebase-id-token"


def test_structured_code_ensemble_preserves_json_contract(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("NOVA_CODE_REVIEW_ENABLED", "true")
    calls = []
    def fake_inference(prompt, history=None):
        calls.append(prompt)
        return "gemini", '{"name":"demo","files":[]}' if len(calls) == 1 else '{"name":"demo","files":[{"path":"README.md","content":"ok"}]}'
    def fake_gemini(prompt, history=None, model=None):
        assert model == "gemini-3.7-flash"
        return "Add a README and check all imports."
    monkeypatch.setattr(providers, "ask_gemini", fake_gemini)
    provider, result = providers.ask_structured_code_ensemble(
        "NOVA CODE STUDIO: build a small app", inference=fake_inference
    )
    assert provider == "gemini"
    assert '"files"' in result
    assert len(calls) == 2
    assert "Return only corrected JSON" in calls[1]


def test_structured_code_ensemble_skips_review_without_gemini_key(monkeypatch):
    monkeypatch.setattr(providers, "get_secret", lambda name: None)
    calls = []
    def fake_inference(prompt, history=None):
        calls.append(prompt)
        return "cloud", '{"name":"demo","files":[{"path":"README.md","content":"ok"}]}'
    assert providers.ask_structured_code_ensemble(
        "NOVA CODE STUDIO: build", inference=fake_inference
    )[0] == "cloud"
    assert len(calls) == 1



def test_openai_responses_adapter_uses_secure_header_and_current_api(monkeypatch):
    monkeypatch.setattr(providers, "get_secret", lambda name: "test-openai-key")
    captured = {}
    def fake_post(url, headers, payload, timeout=35):
        captured.update({"url": url, "headers": headers, "payload": payload, "timeout": timeout})
        return {"output_text": "OpenAI answer"}
    monkeypatch.setattr(providers, "_post_json", fake_post)
    assert providers.ask_openai("Explain this") == "OpenAI answer"
    assert captured["url"] == "https://api.openai.com/v1/responses"
    assert captured["headers"]["Authorization"] == "Bearer test-openai-key"
    assert captured["payload"]["model"] == "gpt-6.2-sol"
    assert captured["payload"]["instructions"]
    assert captured["timeout"] == 60


def test_openai_is_only_selected_when_paid_providers_are_explicitly_enabled(monkeypatch):
    monkeypatch.setattr(providers, "get_secret", lambda name: "configured" if name == "OPENAI_API_KEY" else None)
    monkeypatch.delenv("NOVA_ALLOW_PAID_PROVIDERS", raising=False)
    assert providers.choose_provider("Please code a desktop app") == "gemini"
    monkeypatch.setenv("NOVA_ALLOW_PAID_PROVIDERS", "true")
    assert providers.choose_provider("Please code a desktop app") == "openai"


def test_openai_failure_falls_back_to_free_gemini(monkeypatch):
    monkeypatch.delenv("NOVA_CLOUD_URL", raising=False)
    monkeypatch.delenv("NOVA_CLOUD_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("NOVA_ALLOW_PAID_PROVIDERS", "true")
    monkeypatch.setattr(
        providers, "get_secret",
        lambda name: "configured" if name in {"OPENAI_API_KEY", "GEMINI_API_KEY"} else None,
    )
    monkeypatch.setattr(
        providers, "ask_openai",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            providers.ProviderRequestError("OpenAI unavailable")
        ),
    )
    monkeypatch.setattr(
        providers, "ask_gemini",
        lambda prompt, history=None, model=None: "Free Gemini fallback",
    )
    assert providers.ask_ai("Please write code") == ("gemini", "Free Gemini fallback")



def test_claude_coding_route_prefers_opus_and_has_sonnet_fallback(monkeypatch):
    monkeypatch.delenv("NOVA_CLAUDE_MODEL", raising=False)
    monkeypatch.delenv("NOVA_CLAUDE_CODING_MODEL", raising=False)
    candidates = providers.claude_model_candidates(
        "NOVA SPECIALIST ROLE: CODING\nBuild an application"
    )
    assert candidates == ["claude-opus-5-5", "claude-sonnet-5", "claude-sonnet-4-6"]


def test_claude_general_route_uses_sonnet(monkeypatch):
    monkeypatch.delenv("NOVA_CLAUDE_MODEL", raising=False)
    assert providers.claude_model_candidates("Explain a topic") == [
        "claude-sonnet-5", "claude-haiku-4-5-20251001"
    ]



def test_openai_uses_flagship_model_and_large_output_budget_for_coding(monkeypatch):
    monkeypatch.setattr(providers, "get_secret", lambda name: "test-key")
    captured = {}
    def fake_post(url, headers, payload, timeout=35):
        captured.update(payload)
        return {"output_text": "Code"}
    monkeypatch.setattr(providers, "_post_json", fake_post)
    assert providers.ask_openai(
        "NOVA SPECIALIST ROLE: CODING\nBuild a complete application"
    ) == "Code"
    assert captured["model"] == "gpt-6.2-astra"
    assert captured["max_output_tokens"] == 8192


def test_gemini_uses_large_output_budget_for_coding(monkeypatch):
    monkeypatch.setattr(providers, "get_secret", lambda name: "test-key")
    captured = {}
    def fake_post(url, headers, payload, timeout=35):
        captured.update(payload)
        return {"candidates": [{"content": {"parts": [{"text": "Code"}]}}]}
    monkeypatch.setattr(providers, "_post_json", fake_post)
    assert providers.ask_gemini(
        "NOVA SPECIALIST ROLE: CODING\nBuild a complete application"
    ) == "Code"
    assert captured["generationConfig"]["maxOutputTokens"] == 8192
