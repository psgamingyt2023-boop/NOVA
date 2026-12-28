# NOVA: changed from Open Ultron by Poorav Solanki, 28 December 2026
"""A model name is a claim about a list that changes without telling us.

Two rounds were spent changing the name in the build; both times the name was fine and
the failure was elsewhere. These tests hold the rule that replaces it: ask the provider
what this key can chat with, and when a 404 comes back try the nearest candidate before
anything is said on screen.
"""

import inspect

import pytest

from ultron.server import ultron_brain as b


class _Reply:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            request = type("R", (), {"url": "https://provider.example/v1/chat/completions"})()
            raise b.httpx.HTTPStatusError(
                f"{self.status_code}",
                request=request,
                response=type("S", (), {"status_code": self.status_code})(),
            )

    def json(self):
        return self._data


def test_live_list_keeps_chat_models_and_drops_the_rest(monkeypatch):
    ids = [
        "nvidia/nemotron-3.5-lightning-30b-a3b",
        "nvidia/nv-embedqa-mistral-7b-v2",
        "nvidia/llama-3.2-nemoretriever-1b-vlm-embed-v1",
        "nvidia/llama-3.1-nemotron-safety-guard-8b-v3",
        "qwen/qwen4-35b-a3b",
    ]
    monkeypatch.setattr(
        b.httpx, "get", lambda *a, **k: _Reply(200, {"data": [{"id": i} for i in ids]})
    )
    b._LIVE_MODELS.clear()
    got = b.live_chat_models(
        "https://provider.example/v1/chat/completions", {"Authorization": "Bearer k"}
    )
    assert got == ["nvidia/nemotron-3.5-lightning-30b-a3b", "qwen/qwen4-35b-a3b"]


def test_no_list_is_not_a_failure(monkeypatch):
    monkeypatch.setattr(b.httpx, "get", lambda *a, **k: _Reply(404))
    b._LIVE_MODELS.clear()
    assert b.live_chat_models("https://provider.example/v1/chat/completions", {"A": "b"}) == []
    assert b.live_chat_models("https://provider.example/v1/chat/completions", {}) == []


def test_a_wrong_base_is_tried_the_other_way_round():
    assert b._base_variants("https://p.example/v1/chat/completions") == [
        "https://p.example/chat/completions"
    ]
    assert b._base_variants("https://p.example/chat/completions") == [
        "https://p.example/v1/chat/completions"
    ]


def test_candidates_come_from_the_providers_own_list(monkeypatch):
    monkeypatch.setenv("ULTRON_PROVIDER", "NVIDIA")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    monkeypatch.setattr(
        b.httpx,
        "get",
        lambda *a, **k: _Reply(
            200,
            {
                "data": [
                    {"id": "nvidia/nemotron-3.5-lightning-30b-a3b"},
                    {"id": "nvidia/nemotron-3.5-bolt-e4b"},
                    {"id": "nvidia/nv-embedqa-mistral-7b-v2"},
                ]
            },
        ),
    )
    b._LIVE_MODELS.clear()
    url = "https://integrate.api.nvidia.com/v1/chat/completions"
    got = b.chat_candidates(url, "nvidia/nemotron-3.5-lightning-30b-a3b", {"A": "b"})
    models = [m for u, m in got if u == url]
    assert models and "nvidia/nemotron-3.5-bolt-e4b" in models
    assert "nvidia/nv-embedqa-mistral-7b-v2" not in models


def test_a_404_on_the_configured_model_answers_with_a_live_one(monkeypatch):
    """The failure he kept seeing: one 404 and the assistant gives up."""
    monkeypatch.setenv("ULTRON_PROVIDER", "NVIDIA")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    b._LIVE_MODELS.clear()
    monkeypatch.setattr(
        b.httpx,
        "get",
        lambda *a, **k: _Reply(
            200,
            {
                "data": [
                    {"id": "nvidia/nemotron-3.5-bolt-e4b"},
                    {"id": "nvidia/nemotron-3.5-decision-8b"},
                ]
            },
        ),
    )
    asked = []

    def fake_post(url, json=None, headers=None, timeout=None):
        asked.append(json["model"])
        if json["model"] == "nvidia/nemotron-3.5-lightning-30b-a3b":
            return _Reply(404)
        return _Reply(200, {"model": json["model"], "choices": [{"message": {"role": "assistant", "content": "hello"}}]})

    monkeypatch.setattr(b.httpx, "post", fake_post)
    monkeypatch.setattr(b, "_local", lambda messages: {"role": "assistant", "content": "local"})
    reply = b._chat([{"role": "user", "content": "hi"}], False)
    assert "hello" in reply["content"]
    assert "so I used" in reply["content"]  # he is told which model answered
    assert asked[0] == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert len(asked) > 1


def test_every_failure_names_the_model_and_the_address(monkeypatch):
    monkeypatch.setenv("ULTRON_PROVIDER", "NVIDIA")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    b._LIVE_MODELS.clear()
    monkeypatch.setattr(b.httpx, "get", lambda *a, **k: _Reply(404))

    def always_404(url, json=None, headers=None, timeout=None):
        return _Reply(404)

    monkeypatch.setattr(b.httpx, "post", always_404)
    monkeypatch.setattr(b, "_local", lambda messages: {"role": "assistant", "content": "local"})
    reply = b._chat([{"role": "user", "content": "hi"}], False)
    text = reply["content"]
    assert "nvidia/nemotron-3.5-lightning-30b-a3b" in text
    assert "https://integrate.api.nvidia.com/v1/chat/completions" in text


def test_a_rejected_key_is_not_reported_as_a_missing_model(monkeypatch):
    monkeypatch.setenv("ULTRON_PROVIDER", "NVIDIA")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    b._LIVE_MODELS.clear()
    monkeypatch.setattr(b.httpx, "get", lambda *a, **k: _Reply(404))
    monkeypatch.setattr(b.httpx, "post", lambda *a, **k: _Reply(401))
    monkeypatch.setattr(b, "_local", lambda messages: {"role": "assistant", "content": "local"})
    text = b._chat([{"role": "user", "content": "hi"}], False)["content"]
    assert "key was rejected" in text
    assert "isn't available" not in text


def test_both_chat_paths_ask_the_provider_before_giving_up():
    """The guard that stops a hardcoded name coming back a third time.

    A name may be written down, but a 404 on it must reach the live list in both the
    streamed and the plain path. Remove either and this fails.
    """
    src = inspect.getsource(b)
    assert src.count("chat_candidates(") >= 3  # definition plus both chat paths
    plain = inspect.getsource(b._chat)
    streamed = inspect.getsource(b._chat_stream)
    assert "chat_candidates(" in plain
    assert "chat_candidates(" in streamed
    assert "live_chat_models(" in inspect.getsource(b.chat_candidates)
