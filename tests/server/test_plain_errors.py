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
