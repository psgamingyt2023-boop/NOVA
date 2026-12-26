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
import re
import uuid
from typing import Any, Callable, Mapping, Sequence

from app.brain.contracts import ModelResponse, ModelRole, ToolCall
from app.core.personality import SYSTEM_PERSONALITY
from app.intelligence import providers

# Why this block exists: the transports below sent only the personality text, so the
# model was told who it is and never that it has hands. It answered "I can't open
# Chrome" and "I can't see your screen" while a working tool for both was registered
# in the same request. A model cannot use a tool it was not told it may use.
TOOL_SYSTEM_RULES = (
    "\n\nYou are running inside NOVA on the user's own Windows PC and you have the "
    "tools listed in this request. When he asks for something a tool can do, call the "
    "tool. You do have hands here: open_app, open_website, focus_window, type_text, "
    "send_hotkey, click_target, click_screen, find_on_screen, list_windows, "
    "read_screen and system_diagnostic all work on his PC. For any of those, call the "
    "tool and let NOVA show him the yes or no: asking him in words instead of calling "
    "the tool is a failure, and it is the one mistake he notices most. To press "
    "something on screen, use click_target with its visible label ('Save', 'New tab'); "
    "use find_on_screen first when you do not know the label, and click_screen with "
    "coordinates only when a name cannot be found. Never claim an action happened "
    "unless the tool returned a result. If a tool fails, say what it said. Keep "
    "answers short."
)

def tool_menu(tools: Sequence[Mapping[str, Any]]) -> str:
    """A short, readable list of the tools in this request, for the system message.

    The JSON schema tells a model what it may send; it does not convince it that it
    can act. Naming each tool in the system message is what stopped the model from
    answering "I can't see your screen" with read_screen in the same request.
    """
    lines = []
    for entry in tools or []:
        function = entry.get("function") if isinstance(entry, Mapping) else None
        spec = function if isinstance(function, Mapping) else entry
        name = str(spec.get("name", "") or "").strip()
        if not name:
            continue
        description = " ".join(str(spec.get("description", "") or "").split())
        lines.append("- " + name + (": " + description[:110] if description else ""))
    return "\n\nTools you can call right now:\n" + "\n".join(lines) if lines else ""


GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/"
GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
ACTION_HINTS = (
    "open", "launch", "start", "show me", "list", "focus", "switch", "close",
    "type", "press", "click", "run", "check", "what windows", "which windows",
    "diagnostic", "systeminfo", "ipconfig", "tasklist", "hostname", "whoami",
    "screen", "on my screen", "looking at", "this error",
)


# The verbs that mean "do something", checked as the first word of the sentence or
# straight after "please", "nova", or "can you". This list is the difference between
# an assistant and a chatbot: a word missing here means NOVA answers a command with
# a paragraph instead of doing it.
IMPERATIVE_VERBS = frozenset("""
open launch start close quit kill switch focus show list type press click scroll
move copy paste cut rename delete remove create make write save search find google
look check run execute play pause resume stop mute unmute set turn increase decrease
lower raise remind schedule email send download install uninstall upload zip unzip
extract convert screenshot capture lock sleep shutdown restart minimize maximize
restore organise organize sort clean summarise summarize print backup refresh reload
translate read scan diagnose drag double-click select highlight
""".split())


def looks_actionable(text: str) -> bool:
    """Whether this turn could need a tool.

    Wide on purpose. The old version matched a handful of phrases, so most commands
    ("play something", "remind me at six", "find my resume") took the plain chat path,
    where no tool exists and the only thing NOVA can do is talk about it. The cost of
    being wrong here is one slower turn; the cost of being wrong the other way is an
    assistant that will not act.
    """
    value = " ".join(str(text or "").lower().split())
    if not value:
        return False
    if any(hint in value for hint in ACTION_HINTS):
        return True
    words = re.findall(r"[a-z']+", value)
    if not words:
        return False
    if words[0] in IMPERATIVE_VERBS:
        return True
    if len(words) > 1 and words[0] in ("please", "nova") and words[1] in IMPERATIVE_VERBS:
        return True
    if len(words) > 2 and words[0] in ("can", "could", "would", "will"):
        if "you" in words[:3]:
            index = words.index("you")
            if len(words) > index + 1 and words[index + 1] in IMPERATIVE_VERBS:
                return True
    return False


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
        "systemInstruction": {"parts": [{"text": SYSTEM_PERSONALITY + TOOL_SYSTEM_RULES
                                                + tool_menu(tools)}]},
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
            {"role": "system", "content": SYSTEM_PERSONALITY + TOOL_SYSTEM_RULES
                                          + tool_menu(tools)},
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
    try:
        return providers._post_json(
            GROQ_ENDPOINT, {"Authorization": "Bearer " + key}, payload,
        )
    except providers.ProviderRequestError as error:
        # The free tier allows 8,000 tokens a minute, and a request with tools is a
        # couple of thousand. Groq says how long to wait; wait that, once, then give
        # the turn a second chance instead of showing him a rate-limit error.
        text = str(error)
        if "429" not in text and "rate_limit" not in text.lower():
            raise
        import re as _re
        import time as _time

        match = _re.search(r"try again in ([0-9.]+)\s*s", text)
        wait = min(8.0, float(match.group(1)) + 0.4) if match else 3.0
        _time.sleep(wait)
        return providers._post_json(
            GROQ_ENDPOINT, {"Authorization": "Bearer " + key}, payload,
        )


def nvidia_transport(messages: Sequence[Mapping[str, Any]],
                     tools: Sequence[Mapping[str, Any]],
                     model: str) -> dict[str, Any]:
    """One OpenAI-compatible call to NVIDIA with function tools attached.

    NVIDIA's endpoint is the same shape as Groq's, and measured on 26 December both
    of NOVA's models answer a tool request with a real tool call: "open chrome"
    returns open_app {"target": "chrome"}. Without this transport, a machine with only
    an NVIDIA key had no tool calling at all, and "open chrome" could only ever be a
    sentence.
    """
    key = providers.get_secret("NVIDIA_API_KEY")
    if not key:
        raise providers.ProviderNotConfigured("NVIDIA_API_KEY is not configured.")
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PERSONALITY + TOOL_SYSTEM_RULES
                                          + tool_menu(tools)},
            *_openai_messages(messages),
        ],
        "tools": _openai_tools(tools),
        "tool_choice": "auto",
        "temperature": 0.3,
        "max_tokens": 1200,
    }
    if any(marker in str(model).casefold() for marker in ("nemotron", "reasoning", "lightning")):
        # Its thinking is billed against the same budget as the answer.
        payload["max_tokens"] = 1600
    try:
        return providers._post_json(
            providers.NVIDIA_BASE_URL + "/chat/completions",
            {"Authorization": "Bearer " + key}, payload,
        )
    except providers.ProviderRequestError:
        raise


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
            # NVIDIA first, because it is the brain he chose and it is the key this
            # machine has. Then Groq, then Gemini. Before this, a machine with only an
            # NVIDIA key had no tool calling at all: every action request came back as
            # a sentence, which is exactly "it still can't open an app".
            if providers.get_secret("NVIDIA_API_KEY"):
                self.transport, self.parser, self.provider_name = (
                    nvidia_transport, parse_openai_response, "nvidia")
            elif providers.get_secret("GROQ_API_KEY"):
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
        if self.provider_name == "nvidia":
            return providers.NVIDIA_FAST_MODEL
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
