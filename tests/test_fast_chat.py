"""The ordinary turn: one streamed call, and honest errors when it fails."""
import json
from urllib.error import HTTPError, URLError

import pytest

from app.intelligence import providers


class _FakeStream:
    def __init__(self, pieces, fail_after=None):
        self._lines = []
        for piece in pieces:
            self._lines.append(b'data: ' + json.dumps(
                {"choices": [{"delta": {"content": piece}}]}).encode())
        self._lines.append(b"data: [DONE]")
        self._fail_after = fail_after

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        for index, line in enumerate(self._lines):
            if self._fail_after is not None and index >= self._fail_after:
                raise URLError("connection reset")
            yield line + b"\n"


def _status(**overrides):
    base = {
        "groq_configured": False, "gemini_configured": False,
        "openrouter_configured": False, "local_llama_enabled": False,
        "local_llama_available": False,
    }
    base.update(overrides)
    return base


def test_deltas_arrive_in_order_and_join_into_the_answer(monkeypatch):
    pieces = ["Ho ", "gaya ", "sir."]
    monkeypatch.setattr(providers, "provider_status", lambda: _status(groq_configured=True))
    # These tests are about Groq's own behaviour, so the legacy fallback is on: it is
    # off by default now that NVIDIA is the brain.
    monkeypatch.setattr(providers, "legacy_fallback_enabled", lambda: True)
    monkeypatch.setattr(providers, "get_secret", lambda name: "test-key")
    monkeypatch.setattr(providers, "urlopen", lambda request, timeout=0: _FakeStream(pieces))
    seen = []
    provider, text = providers.stream_chat("kya haal hai", on_delta=seen.append)
    assert provider == "groq"
    assert seen == pieces
    assert text == "Ho gaya sir."


def _no_fallback(monkeypatch):
    def unavailable(prompt, history=None):
        raise providers.ProviderNotConfigured("no other engine in this test")

    monkeypatch.setattr(providers, "ask_ai", unavailable)


def test_an_empty_stream_is_an_error_not_an_empty_answer(monkeypatch):
    monkeypatch.setattr(providers, "provider_status", lambda: _status(groq_configured=True))
    # These tests are about Groq's own behaviour, so the legacy fallback is on: it is
    # off by default now that NVIDIA is the brain.
    monkeypatch.setattr(providers, "legacy_fallback_enabled", lambda: True)
    monkeypatch.setattr(providers, "get_secret", lambda name: "test-key")
    monkeypatch.setattr(providers, "urlopen", lambda request, timeout=0: _FakeStream([]))
    _no_fallback(monkeypatch)
    with pytest.raises(providers.ProviderRequestError):
        providers.stream_chat("hello")


def test_a_dropped_connection_mid_stream_is_reported(monkeypatch):
    monkeypatch.setattr(providers, "provider_status", lambda: _status(groq_configured=True))
    # These tests are about Groq's own behaviour, so the legacy fallback is on: it is
    # off by default now that NVIDIA is the brain.
    monkeypatch.setattr(providers, "legacy_fallback_enabled", lambda: True)
    monkeypatch.setattr(providers, "get_secret", lambda name: "test-key")
    monkeypatch.setattr(
        providers, "urlopen", lambda request, timeout=0: _FakeStream(["half"], fail_after=1)
    )
    _no_fallback(monkeypatch)
    with pytest.raises(providers.ProviderRequestError):
        providers.stream_chat("hello")


def _http_error(code, message):
    import io
    body = io.BytesIO(json.dumps({"error": {"message": message}}).encode())
    return HTTPError("https://example.test", code, "err", {}, body)


def test_rate_limit_and_server_errors_say_something_useful(monkeypatch):
    monkeypatch.setattr(providers, "provider_status", lambda: _status(groq_configured=True))
    # These tests are about Groq's own behaviour, so the legacy fallback is on: it is
    # off by default now that NVIDIA is the brain.
    monkeypatch.setattr(providers, "legacy_fallback_enabled", lambda: True)
    monkeypatch.setattr(providers, "get_secret", lambda name: "test-key")

    def raise_429(request, timeout=0):
        raise _http_error(429, "Rate limit reached for gpt-oss-120b")

    monkeypatch.setattr(providers, "urlopen", raise_429)
    with pytest.raises(providers.ProviderRequestError) as error:
        providers.stream_chat("hello")
    assert "rate limit" in str(error.value).lower()

    def raise_500(request, timeout=0):
        raise _http_error(500, "internal")

    monkeypatch.setattr(providers, "urlopen", raise_500)
    with pytest.raises(providers.ProviderRequestError) as error:
        providers.stream_chat("hello")
    assert "server problem" in str(error.value).lower()


def test_a_rejected_key_says_the_key_was_rejected(monkeypatch):
    monkeypatch.setattr(providers, "provider_status", lambda: _status(groq_configured=True))
    # These tests are about Groq's own behaviour, so the legacy fallback is on: it is
    # off by default now that NVIDIA is the brain.
    monkeypatch.setattr(providers, "legacy_fallback_enabled", lambda: True)
    monkeypatch.setattr(providers, "get_secret", lambda name: "bad-key")

    def raise_401(request, timeout=0):
        raise _http_error(401, "Invalid API Key")

    monkeypatch.setattr(providers, "urlopen", raise_401)
    with pytest.raises(providers.ProviderRequestError) as error:
        providers.stream_chat("hello")
    assert "rejected" in str(error.value).lower()


def test_no_provider_at_all_says_so_instead_of_hanging(monkeypatch):
    monkeypatch.setattr(providers, "provider_status", lambda: _status())
    monkeypatch.setattr(providers, "get_secret", lambda name: "")
    with pytest.raises(providers.ProviderRequestError):
        providers.stream_chat("hello")


def test_ordinary_turns_stream_and_hard_turns_take_the_brain():
    from app.brain.tool_router import looks_actionable
    from app.intelligence.ensemble import is_hard

    assert not is_hard("kya haal hai") and not looks_actionable("kya haal hai")
    assert is_hard("debug the failing test in the payments module")
    assert looks_actionable("open notepad")
