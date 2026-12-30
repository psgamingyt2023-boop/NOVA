"""One plain sentence for a failed provider call.

Every path that turns a provider exception into words he reads uses this file:
the streaming reply route, the agent stream bridge, and the brain's own fallback
note. It exists on its own so it can be tested without a server, and so there is
exactly one place where the wording lives.

Why the wording matters, measured against the provider itself: NVIDIA's gateway
answers 404 "404 page not found" for a model it will not serve on
/v1/chat/completions - bigcode/starcoder2-15b does this even with no key at all -
while a chat model answers 401 without a key and 403 with a bad one. So a 404
means "that model is not a chat model here", not "your key is wrong". Getting
that backwards sends him to re-enter a key that was never the problem.
"""

from __future__ import annotations

import os

#: Names that mean "the network, not the provider".
_UNREACHABLE: tuple[type[BaseException], ...] = ()
try:  # httpx is a hard dependency of the server, but this module stays importable without it
    import httpx

    _UNREACHABLE = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.RemoteProtocolError)
except Exception:  # noqa: BLE001
    pass

PROVIDER_LABELS = {
    "nvidia": "NVIDIA",
    "openrouter": "OpenRouter",
    "gemini": "Google",
    "openai": "OpenAI",
    "anthropic": "Claude",
    "groq": "Groq",
    "deepseek": "DeepSeek",
    "custom": "your provider",
}


def error_status(exc: BaseException) -> int:
    """The HTTP status inside an exception, or 0 when there isn't one."""
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if isinstance(status, int):
        return status
    text = str(exc)
    for code in (400, 401, 403, 404, 408, 409, 422, 429, 500, 502, 503, 504):
        if str(code) in text:
            return code
    return 0


def provider_label(provider: str = "") -> str:
    name = (provider or os.environ.get("ULTRON_BRAIN_PROVIDER", "") or "").strip().lower()
    return PROVIDER_LABELS.get(name, name or "The model")


def plain_reason(exc: BaseException) -> str:
    """What went wrong, in words, with no URL and no exception class."""
    status = error_status(exc)
    if status in (401, 403):
        return "the key was rejected"
    if status == 404:
        return "that model isn't available on this endpoint"
    if status == 429:
        return "it is being rate limited"
    if status == 400:
        return "the provider refused the request"
    if status >= 500:
        return "the provider had a problem"
    if isinstance(exc, (*_UNREACHABLE, TimeoutError)):
        return "I couldn't reach it"
    return "it failed"


def plain_failure(exc: BaseException, model: str = "", provider: str = "") -> str:
    """The whole sentence he reads in the reply bubble."""
    label = provider_label(provider)
    status = error_status(exc)
    which = f" ({model})" if model and status == 404 else ""
    if status in (401, 403):
        action = "Check the key in Settings > AI provider."
    elif status == 404:
        action = "Pick another model in Settings > AI provider."
    elif status == 429:
        action = "Wait a moment and ask again."
    elif status >= 500:
        action = "That is their side, not yours: try again in a minute."
    elif isinstance(exc, (*_UNREACHABLE, TimeoutError)):
        action = "Check the connection, then ask again."
    else:
        action = "Check Settings > AI provider, then ask again."
    return f"{label} didn't answer: {plain_reason(exc)}{which}. {action}"
