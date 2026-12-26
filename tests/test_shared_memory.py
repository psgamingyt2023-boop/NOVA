"""One memory and one conversation, whichever model answers.

He asked for one brain, not a menu, and he chose NVIDIA as that brain. So the two
things that must never depend on which model replied are: what NOVA remembers about
him, and what was said in this conversation. Both are assembled once, in the window,
and handed to every provider as the same text.

The routing table is checked here too, because it is the part that decides whether
the brain he chose actually answers: NVIDIA first for the work that needs thinking,
Groq first for a one-word turn because it is measurably faster.
"""
import json

import pytest

from app.brain import tool_router
from app.intelligence import model_roles, providers

MEMORY = ("What NOVA remembers about him:\n"
          "- He is Poorav, and he prefers Hinglish.\n"
          "- His sister is Priya.")
TURN = "what should I do about the installer tonight"


def _prompt():
    return TURN + "\n\n" + MEMORY


def _registry_tools():
    return [{"name": "open_app",
             "description": "Open an app",
             "parameters": {"type": "object", "properties": {}}}]


def test_the_same_memory_reaches_every_provider(monkeypatch):
    """The memory block is built once, so it cannot differ per model."""
    seen = {}

    def fake_post(url, headers=None, payload=None, **kwargs):
        seen["gemini"] = json.dumps(payload)
        return {}

    monkeypatch.setattr(providers, "get_secret", lambda name: "test-key")
    monkeypatch.setattr(providers, "_post_json", fake_post)
    tool_router.gemini_transport([{"role": "user", "content": _prompt()}],
                                 _registry_tools(), "gemini-3.8-flash")

    def capture_groq(url, headers=None, payload=None, **kwargs):
        seen["groq"] = json.dumps(payload)
        return {}

    monkeypatch.setattr(providers, "_post_json", capture_groq)
    tool_router.groq_transport([{"role": "user", "content": _prompt()}],
                               _registry_tools(), "openai/gpt-oss-20b")

    for name, payload in seen.items():
        assert "Poorav" in payload, name
        assert "Priya" in payload, name
        assert TURN in payload, name


def test_the_ordinary_chat_path_carries_the_same_memory(monkeypatch):
    """The streamed path is a different function, and it must not lose the block."""
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return iter([])

        def __exit__(self, *args):
            return False

    def fake_urlopen(request, timeout=None):
        captured["body"] = request.data.decode("utf-8")
        return FakeResponse()

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)
    with pytest.raises(providers.ProviderRequestError):
        providers.stream_openai_compatible(
            "https://example.invalid/v1", "test-key", "qwen/qwen4-35b-a3b",
            _prompt(), [{"role": "user", "content": "earlier turn"}])
    body = captured["body"]
    assert "Poorav" in body and "Priya" in body
    assert "earlier turn" in body


def test_the_brain_he_chose_answers_the_thinking_work(monkeypatch):
    monkeypatch.setattr(model_roles, "_provider_ready", lambda provider: True)
    reasoning = model_roles.candidates_for("reasoning")
    coding = model_roles.candidates_for("coding")
    general = model_roles.candidates_for("general")
    assert reasoning[0][0] == "nvidia"
    assert coding[0][0] == "nvidia"
    assert general[0][0] == "nvidia"


def test_a_quick_turn_still_goes_to_the_fastest_model(monkeypatch):
    """NVIDIA is the brain, not the fastest thing on this key: 1.6 s against 0.54 s."""
    monkeypatch.setattr(model_roles, "_provider_ready", lambda provider: True)
    assert model_roles.candidates_for("trivial")[0][0] == "groq"
    assert model_roles.candidates_for("fast")[0][0] == "groq"


def test_a_provider_with_no_key_is_skipped_rather_than_tried(monkeypatch):
    monkeypatch.setattr(model_roles, "_provider_ready",
                        lambda provider: provider == "nvidia")
    assert {provider for provider, _model in model_roles.candidates_for("reasoning")} == {"nvidia"}


def test_a_model_that_only_thinks_is_a_failure_not_an_empty_answer(monkeypatch):
    """Measured: nemotron-3.5-lightning spent 64 tokens thinking and answered nothing.

    That must reach him as a failure with a reason, never as an empty reply that
    looks like NOVA had nothing to say.
    """
    class FakeResponse:
        def __enter__(self):
            return iter([
                b'data: {"choices":[{"delta":{"reasoning_content":"thinking..."}}]}\n',
                b"data: [DONE]\n",
            ])

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(providers, "urlopen", lambda request, timeout=None: FakeResponse())
    with pytest.raises(providers.ProviderRequestError) as error:
        providers.stream_openai_compatible(
            "https://example.invalid/v1", "test-key",
            "nvidia/nemotron-3.5-lightning-30b-a3b", "hello")
    assert "thinking" in str(error.value)


def test_the_fast_and_big_nvidia_ids_are_ones_that_answered_a_real_call():
    """Both were measured on 26 Dec with a tool list attached: 1.6 s and 1.2 s."""
    assert providers.NVIDIA_FAST_MODEL == "qwen/qwen4-35b-a3b"
    assert providers.NVIDIA_BIG_MODEL == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert providers.NVIDIA_FAST_MODEL in providers.nvidia_model_candidates("hi")
    assert providers.NVIDIA_BIG_MODEL in providers.nvidia_model_candidates(
        "explain why the build failed")
