"""A failed provider call reads as a sentence, never as an exception and a URL."""

from __future__ import annotations

import pytest

from ultron.server.plain_errors import error_status, plain_failure, plain_reason


def _http_error(status: int, url: str = "https://integrate.api.nvidia.com/v1/chat/completions"):
    httpx = pytest.importorskip("httpx")
    request = httpx.Request("POST", url)
    response = httpx.Response(status, request=request)
    return httpx.HTTPStatusError(
        f"Client error '{status} Not Found' for url '{url}'", request=request, response=response
    )


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429, 500, 503])
def test_no_exception_and_no_url_reach_the_reply(status: int) -> None:
    text = plain_failure(_http_error(status), "bigcode/starcoder2-15b")
    assert "http" not in text.lower()
    assert "client error" not in text.lower()
    assert "HTTPStatusError" not in text
    assert text.endswith(".")


def test_a_404_says_pick_another_model_and_names_the_model() -> None:
    text = plain_failure(_http_error(404), "bigcode/starcoder2-15b")
    assert "bigcode/starcoder2-15b" in text
    assert "Pick another model" in text
    assert "key" not in text.lower(), "a 404 is not a key problem, and saying so sends him to the wrong place"


def test_a_401_or_403_sends_him_to_the_key() -> None:
    for status in (401, 403):
        text = plain_failure(_http_error(status), "nvidia/nemotron-3.5-lightning-30b-a3b")
        assert "key" in text.lower()
        assert "Pick another model" not in text


def test_the_status_is_read_from_the_exception() -> None:
    assert error_status(_http_error(404)) == 404
    assert error_status(RuntimeError("boom")) == 0


def test_reasons_are_plain_words() -> None:
    assert plain_reason(_http_error(404)) == "that model isn't available on this endpoint"
    assert plain_reason(_http_error(429)) == "it is being rate limited"


def test_a_code_completion_model_is_not_offered_as_a_chat_model() -> None:
    """Measured against NVIDIA: starcoder2 answers 404 on /chat/completions with no key."""
    import pytest as _pytest

    ub = _pytest.importorskip("ultron.server.ultron_brain")
    assert ub._chat_capable("bigcode/starcoder2-15b") is False
    assert ub._chat_capable("nvidia/nemotron-3.5-lightning-30b-a3b") is True
    assert ub._chat_capable("google/gemma-3-12b-it") is True
    assert ub._chat_capable("nvidia/nv-embedqa-mistral-7b-v2") is False


def test_a_pinned_conversation_model_cannot_outlive_the_list(monkeypatch) -> None:
    """His Settings change did nothing because the conversation kept its pinned model."""
    pytest.importorskip("fastapi")
    from ultron.server.routes import _usable_model

    monkeypatch.setenv("ULTRON_BRAIN_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b")
    assert _usable_model("bigcode/starcoder2-15b") == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert _usable_model("default") == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert _usable_model("nvidia/nemotron-3.5-lightning-30b-a3b") == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert _usable_model("qwen3:8b") == "qwen3:8b", "a local chat model is left alone"


def test_the_engine_switches_once_and_says_so(monkeypatch) -> None:
    """Against the live gateway: starcoder2 404s, the engine retries once and tells him."""
    import httpx

    from ultron.engine.nim import NIMEngine

    calls: list[str] = []

    def fake_post(self, url, json=None, headers=None):
        model = (json or {}).get("model", "")
        calls.append(model)
        request = httpx.Request("POST", f"https://integrate.api.nvidia.com{url}")
        if model.startswith("bigcode/"):
            return httpx.Response(404, request=request, text="404 page not found")
        return httpx.Response(
            200,
            request=request,
            json={"choices": [{"message": {"role": "assistant", "content": "hi there"}}]},
        )

    def fake_get(self, url, headers=None):
        request = httpx.Request("GET", f"https://integrate.api.nvidia.com{url}")
        return httpx.Response(
            200,
            request=request,
            json={"data": [{"id": "bigcode/starcoder2-15b"}, {"id": "nvidia/nemotron-3.5-lightning-30b-a3b"}]},
        )

    monkeypatch.setattr(httpx.Client, "post", fake_post, raising=True)
    monkeypatch.setattr(httpx.Client, "get", fake_get, raising=True)

    from ultron.core.types import Message, Role

    data = NIMEngine(host="https://integrate.api.nvidia.com").generate(
        [Message(role=Role.USER, content="hi")], model="bigcode/starcoder2-15b", max_tokens=5
    )
    assert calls == ["bigcode/starcoder2-15b", "nvidia/nemotron-3.5-lightning-30b-a3b"], "one switch, one retry"
    assert data["switched_to"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert data["content"].startswith("Switched to nvidia/nemotron-3.5-lightning-30b-a3b")


def test_the_answer_is_pulled_out_and_the_reasoning_is_not() -> None:
    pytest.importorskip("fastapi")
    from ultron.engine.nim import final_answer_from

    labelled = "Thinking...\n\n1. Consider.\n\nFinal answer: Hi there, friend!"
    assert final_answer_from(labelled) == "Hi there, friend!"

    unlabelled = "Here's a thinking process:\n\n1. Analyze.\n\nDrafting - Attempt 4:\n\nA for loop repeats a block of code."
    assert final_answer_from(unlabelled) == "A for loop repeats a block of code."


def test_a_reasoning_model_does_not_put_its_scratch_work_in_the_reply() -> None:
    pytest.importorskip("fastapi")
    from ultron.engine.nim import NIMEngine

    data = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "reasoning_content": "Here's a thinking process:\n\n1. Analyze.\n\nFinal answer: Hello!",
                }
            }
        ]
    }
    result = NIMEngine._normalise(data, [], "nvidia/nemotron-3.5-lightning-30b-a3b")
    assert result["content"] == "Hello!"
    assert "thinking process" not in result["content"].lower()
    assert "reasoning" in result, "the reasoning is kept, just not in the reply"
