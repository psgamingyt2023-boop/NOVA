"""NVIDIA NIM is a second free brain, in the same shape as Groq and Gemini."""
from app.intelligence import providers


def test_nvidia_is_in_the_provider_status(monkeypatch):
    monkeypatch.setattr(providers, "get_secret", lambda name: "nvapi-test" if name == "NVIDIA_API_KEY" else "")
    monkeypatch.setattr(providers, "read_error", lambda name: "")
    assert providers.provider_status().get("nvidia_configured") is True


def test_nvidia_model_candidates_lead_with_the_default(monkeypatch):
    monkeypatch.delenv("NOVA_NVIDIA_MODEL", raising=False)
    monkeypatch.delenv("NOVA_NVIDIA_FALLBACK_MODELS", raising=False)
    candidates = providers.nvidia_model_candidates()
    assert candidates[0] == providers.DEFAULT_NVIDIA_MODEL
    assert len(candidates) >= 2


def test_a_groq_failure_falls_through_to_nvidia(monkeypatch):
    """The point of a second free provider: a rate limit on one is not a dead turn."""
    monkeypatch.setattr(providers, "get_secret", lambda name: "key-" + name)
    monkeypatch.setattr(providers, "read_error", lambda name: "")
    monkeypatch.setattr(providers, "provider_status", lambda: {
        "groq_configured": True, "nvidia_configured": True,
        "gemini_configured": False, "openrouter_configured": False,
        "openai_configured": False, "claude_configured": False,
    })

    def fake_stream(base_url, key, model, prompt, history=None, on_delta=None,
                    extra_headers=None):
        if base_url == providers.GROQ_BASE_URL:
            raise providers.ProviderRequestError("HTTP 429 rate limit")
        return "answer from nvidia"

    monkeypatch.setattr(providers, "stream_openai_compatible", fake_stream)
    provider, text = providers.stream_chat("hello", history=[])
    assert provider == "nvidia"
    assert text == "answer from nvidia"
