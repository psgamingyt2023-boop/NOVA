"""Provider tool calling for NOVABrain.

NOVAEngineRouter never returns a tool call, so the ToolRegistry and the approval
gate in NOVABrain had nothing to act on. This router closes that gap: it asks a
provider that supports native function calling, turns the provider's function
calls into ModelResponse.tool_calls, and falls back to the existing engine for
ordinary conversation.

Two native providers are wired: Groq (OpenAI-compatible function calling, the
free default NOVA ships) and Gemini (function declarations). The router picks
Groq when GROQ_API_KEY is configured and Gemini otherwise. The translation and
parsing are provider-neutral in shape, so another native provider is one
transport function away.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Callable, Mapping, Sequence

from app.brain.contracts import ModelResponse, ModelRole, ToolCall
from app.core.personality import SYSTEM_PERSONALITY
from app.intelligence import providers

GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/"
GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
ACTION_HINTS = (
    "open", "launch", "start", "show me", "list", "focus", "switch", "close",
    "type", "press", "click", "run", "check", "what windows", "which windows",
    "diagnostic", "systeminfo", "ipconfig", "tasklist", "hostname", "whoami",
    "screen", "on my screen", "looking at", "this error",
)


def looks_actionable(text: str) -> bool:
    """Cheap gate so ordinary chat never pays for a tool-capable round trip."""
    value = " ".join(str(text or "").lower().split())
    if not value:
        return False
    return any(hint in value for hint in ACTION_HINTS)


def _contents(messages: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Translate NOVA's transcript into Gemini contents, merging same-role turns."""
    contents: list[dict[str, Any]] = []

    def add(role: str, parts: list[dict[str, Any]]) -> None:
        if not parts:
            return
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": role, "parts": list(parts)})

    for message in messages:
        role = message.get("role")
        if role == "system":
            continue
        if role == "user":
            add("user", [{"text": str(message.get("content", ""))[:12000]}])
        elif role == "assistant":
            parts: list[dict[str, Any]] = []
            if message.get("content"):
                parts.append({"text": str(message["content"])[:12000]})
            for call in message.get("tool_calls") or []:
                parts.append({"functionCall": {
                    "name": str(call.get("name", "")),
                    "args": dict(call.get("arguments") or {}),
                }})
            add("model", parts)
        elif role == "tool":
            add("user", [{"functionResponse": {
                "name": str(message.get("name") or "tool"),
                "response": {"result": str(message.get("content", ""))[:8000]},
            }}])
    return contents


def _declarations(tools: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    declarations = []
    for tool in tools:
        declaration: dict[str, Any] = {
            "name": str(tool.get("name", "")),
            "description": str(tool.get("description", "")),
        }
        parameters = tool.get("parameters")
        if parameters:
            declaration["parameters"] = parameters
        declarations.append(declaration)
    return declarations


def parse_gemini_response(payload: Mapping[str, Any]) -> tuple[str, list[ToolCall]]:
    """Return the assistant text and any function calls, in order."""
    text_parts: list[str] = []
    calls: list[ToolCall] = []
    for candidate in payload.get("candidates") or []:
        content = candidate.get("content") or {}
        for part in content.get("parts") or []:
            if isinstance(part.get("functionCall"), dict):
                call = part["functionCall"]
                calls.append(ToolCall(
                    call_id="call_" + uuid.uuid4().hex[:12],
                    name=str(call.get("name", "")),
                    arguments=dict(call.get("args") or {}),
                ))
            elif "text" in part:
                text_parts.append(str(part["text"]))
    return "\n".join(part for part in text_parts if part).strip(), calls


def gemini_transport(messages: Sequence[Mapping[str, Any]],
                     tools: Sequence[Mapping[str, Any]],
                     model: str) -> dict[str, Any]:
    """One generateContent call with function declarations attached."""
    key = providers.get_secret("GEMINI_API_KEY")
    if not key:
        raise providers.ProviderNotConfigured("GEMINI_API_KEY is not configured.")
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PERSONALITY}]},
        "contents": _contents(messages),
        "tools": [{"functionDeclarations": _declarations(tools)}],
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 1400},
    }
    return providers._post_json(
        GEMINI_ENDPOINT + model + ":generateContent",
        {"x-goog-api-key": key},
        payload,
    )


def _openai_messages(messages: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Translate NOVA's transcript into OpenAI-style chat messages."""
    out: list[dict[str, Any]] = []
    for message in messages:
        role = message.get("role")
        if role == "system":
            continue
        if role == "user":
            out.append({"role": "user", "content": str(message.get("content", ""))[:12000]})
        elif role == "assistant":
            entry: dict[str, Any] = {
                "role": "assistant",
                "content": str(message.get("content") or "")[:12000],
            }
            calls = list(message.get("tool_calls") or [])
            if calls:
                entry["tool_calls"] = [
                    {
                        "id": str(call.get("id") or "call_" + uuid.uuid4().hex[:12]),
                        "type": "function",
                        "function": {
                            "name": str(call.get("name", "")),
                            "arguments": json.dumps(dict(call.get("arguments") or {})),
                        },
                    }
                    for call in calls
                ]
            out.append(entry)
        elif role == "tool":
            out.append({
                "role": "tool",
                "tool_call_id": str(message.get("tool_call_id") or ""),
                "content": str(message.get("content", ""))[:8000],
            })
    return out


def _openai_tools(tools: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    specs = []
    for tool in tools:
        function: dict[str, Any] = {
            "name": str(tool.get("name", "")),
            "description": str(tool.get("description", "")),
            "parameters": tool.get("parameters") or {"type": "object", "properties": {}},
        }
        specs.append({"type": "function", "function": function})
    return specs


def parse_openai_response(payload: Mapping[str, Any]) -> tuple[str, list[ToolCall]]:
    """Return the assistant text and any tool calls from an OpenAI-shaped reply."""
    choices = payload.get("choices") or []
    if not choices:
        return "", []
    message = (choices[0] or {}).get("message") or {}
    text = str(message.get("content") or "").strip()
    calls: list[ToolCall] = []
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        raw = function.get("arguments")
        try:
            arguments = json.loads(raw) if isinstance(raw, str) and raw.strip() else (raw or {})
        except (TypeError, ValueError):
            arguments = {}
        if not isinstance(arguments, dict):
            arguments = {"value": arguments}
        calls.append(ToolCall(
            call_id=str(call.get("id") or "call_" + uuid.uuid4().hex[:12]),
            name=str(function.get("name", "")),
            arguments=arguments,
        ))
    return text, calls


def groq_transport(messages: Sequence[Mapping[str, Any]],
                   tools: Sequence[Mapping[str, Any]],
                   model: str) -> dict[str, Any]:
    """One OpenAI-compatible chat call on Groq with function tools attached."""
    key = providers.get_secret("GROQ_API_KEY")
    if not key:
        raise providers.ProviderNotConfigured("GROQ_API_KEY is not configured.")
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PERSONALITY},
            *_openai_messages(messages),
        ],
        "tools": _openai_tools(tools),
        "tool_choice": "auto",
        "temperature": 0.3,
        "max_completion_tokens": 1400,
    }
    # gpt-oss models reason before they answer; keep that cheap on a free tier.
    if model.startswith("openai/gpt-oss"):
        payload["reasoning_effort"] = "low"
    return providers._post_json(
        GROQ_ENDPOINT, {"Authorization": "Bearer " + key}, payload,
    )


class ToolCallingRouter:
    """Use native tool calling when it can help, and the existing engine otherwise."""

    def __init__(self, inner: Any = None, model: str | None = None,
                 transport: Callable[..., dict[str, Any]] | None = None,
                 parser: Callable[[Mapping[str, Any]], tuple[str, list[ToolCall]]] | None = None,
                 provider_name: str | None = None):
        if inner is None:
            from app.brain.provider_adapter import NOVAEngineRouter
            inner = NOVAEngineRouter()
        self.inner = inner
        self.model = model
        if transport is None:
            # Groq is the shipped free default; Gemini stays as the alternate.
            if providers.get_secret("GROQ_API_KEY"):
                self.transport, self.parser, self.provider_name = (
                    groq_transport, parse_openai_response, "groq")
            else:
                self.transport, self.parser, self.provider_name = (
                    gemini_transport, parse_gemini_response, "gemini")
        else:
            self.transport = transport
            self.parser = parser or parse_gemini_response
            self.provider_name = provider_name or "gemini"
        self.last_provider = "nova"
        self.last_used_tools = False

    def _model(self) -> str:
        if self.model:
            return self.model
        if self.provider_name == "groq":
            return providers.DEFAULT_GROQ_MODEL
        return providers.DEFAULT_GEMINI_MODEL

    @staticmethod
    def _needs_tools(messages: Sequence[Mapping[str, Any]]) -> bool:
        # A tool result in the transcript means NOVA is mid-loop: finish the turn.
        if any(message.get("role") == "tool" for message in messages):
            return True
        for message in reversed(messages):
            if message.get("role") == "user":
                return looks_actionable(str(message.get("content", "")))
        return False

    def complete(self, role: ModelRole, messages: list[Mapping[str, Any]],
                 tools: list[Mapping[str, Any]]) -> ModelResponse:
        if not tools or not self._needs_tools(messages):
            self.last_used_tools = False
            return self.inner.complete(role, messages, tools)
        try:
            payload = self.transport(messages, tools, self._model())
        except (providers.ProviderNotConfigured, providers.ProviderRequestError):
            self.last_used_tools = False
            return self.inner.complete(role, messages, tools)
        text, calls = self.parser(payload)
        if calls:
            self.last_used_tools = True
            self.last_provider = self.provider_name + "-tools"
            return ModelResponse(text=text, tool_calls=tuple(calls))
        self.last_used_tools = False
        if text:
            self.last_provider = self.provider_name
            return ModelResponse(text=text)
        return self.inner.complete(role, messages, tools)
