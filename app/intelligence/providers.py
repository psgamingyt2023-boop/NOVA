"""Opt-in Claude/Gemini API adapters.

No request is sent unless the UI explicitly enables paid AI and the user confirms
that individual request. Credentials are read from environment variables only.
"""
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.core.personality import SYSTEM_PERSONALITY


class ProviderNotConfigured(RuntimeError):
    pass


class ProviderRequestError(RuntimeError):
    pass


def provider_status():
    return {
        "claude_configured": bool(os.getenv("ANTHROPIC_API_KEY")),
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
    }


def choose_provider(prompt):
    """Route code/deep-reasoning prompts to Claude; everyday prompts to Gemini."""
    deep = re.search(
        r"\b(code|coding|debug|program|architecture|algorithm|reason|analyse|analyze|"
        r"compare deeply|complex|math proof|refactor|design system)\b",
        prompt,
        flags=re.IGNORECASE,
    )
    return "claude" if deep else "gemini"


def _post_json(url, headers, payload, timeout=35):
    data = json.dumps(payload).encode("utf-8")
    request = Request(url, data=data, headers={
        **headers, "Content-Type": "application/json"
    }, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read(2_000_000).decode("utf-8"))
    except HTTPError as error:
        detail = error.read(1200).decode("utf-8", errors="replace")
        raise ProviderRequestError(
            f"AI provider returned HTTP {error.code}: {detail}"
        ) from error
    except (URLError, TimeoutError, OSError, ValueError) as error:
        raise ProviderRequestError(f"AI provider connection failed: {error}") from error


def ask_claude(prompt, history=None):
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        raise ProviderNotConfigured("ANTHROPIC_API_KEY is not configured.")
    messages = []
    for item in (history or [])[-12:]:
        if item.get("role") in ("user", "assistant") and item.get("content"):
            messages.append({"role": item["role"], "content": item["content"][:12000]})
    messages.append({"role": "user", "content": prompt[:12000]})
    result = _post_json(
        "https://api.anthropic.com/v1/messages",
        {"x-api-key": key, "anthropic-version": "2023-06-01"},
        {
            "model": os.getenv("NOVA_CLAUDE_MODEL", "claude-haiku-4-5-20251001"),
            "max_tokens": 1200,
            "system": SYSTEM_PERSONALITY,
            "messages": messages,
        },
    )
    return "".join(
        part.get("text", "") for part in result.get("content", [])
        if part.get("type") == "text"
    ).strip()


def ask_gemini(prompt, history=None):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise ProviderNotConfigured("GEMINI_API_KEY is not configured.")
    contents = []
    for item in (history or [])[-12:]:
        role = item.get("role")
        text = item.get("content")
        if role in ("user", "assistant") and text:
            contents.append({
                "role": "user" if role == "user" else "model",
                "parts": [{"text": str(text)[:12000]}],
            })
    contents.append({"role": "user", "parts": [{"text": prompt[:12000]}]})
    result = _post_json(
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + os.getenv("NOVA_GEMINI_MODEL", "gemini-2.5-flash")
        + ":generateContent",
        {"x-goog-api-key": key},
        {
            "systemInstruction": {"parts": [{"text": SYSTEM_PERSONALITY}]},
            "contents": contents,
            "generationConfig": {"maxOutputTokens": 1200, "temperature": 0.6},
        },
    )
    candidates = result.get("candidates", [])
    if not candidates:
        raise ProviderRequestError("Gemini returned no response. Try again.")
    parts = candidates[0].get("content", {}).get("parts", [])
    return "".join(part.get("text", "") for part in parts).strip()


def ask_ai(prompt, history=None):
    preferred = choose_provider(prompt)
    status = provider_status()
    ordered = [preferred, "gemini" if preferred == "claude" else "claude"]
    for provider in ordered:
        if not status[f"{provider}_configured"]:
            continue
        if provider == "claude":
            return provider, ask_claude(prompt, history)
        return provider, ask_gemini(prompt, history)
    raise ProviderNotConfigured(
        "No AI key is configured. Add ANTHROPIC_API_KEY or GEMINI_API_KEY "
        "to your local .env file. NOVA has not sent any request."
    )
