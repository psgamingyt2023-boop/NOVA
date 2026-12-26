"""Action requests must reach the brain he chose, with tools attached.

His machine has an NVIDIA key and no Groq or Gemini key. Before this, the tool router
only knew Groq and Gemini, so on his machine every action request fell through to a
plain text answer: it said something and nothing opened. Measured on 26 December: both
NVIDIA models answer a tool request with a real tool call.
"""
import json

import pytest

from app.brain import tool_router
from app.intelligence import providers


TOOLS = [{"name": "open_app", "description": "Open an app",
          "parameters": {"type": "object",
                         "properties": {"target": {"type": "string"}},
                         "required": ["target"]}}]


def _keys(monkeypatch, *, nvidia=True, groq=False, gemini=False):
    keys = {"NVIDIA_API_KEY": "nvapi-test" if nvidia else "",
            "GROQ_API_KEY": "gsk-test" if groq else "",
            "GEMINI_API_KEY": "gem-test" if gemini else ""}
    monkeypatch.setattr(providers, "get_secret", lambda name: keys.get(name, ""))


def test_the_tool_router_uses_nvidia_when_that_is_the_key_he_has(monkeypatch):
    _keys(monkeypatch)
    router = tool_router.ToolCallingRouter(inner=object())
    assert router.provider_name == "nvidia"
    assert router.transport is tool_router.nvidia_transport
    assert router._model() == providers.NVIDIA_FAST_MODEL


def test_groq_is_still_used_when_there_is_no_nvidia_key(monkeypatch):
    _keys(monkeypatch, nvidia=False, groq=True)
    router = tool_router.ToolCallingRouter(inner=object())
    assert router.provider_name == "groq"


def test_the_nvidia_request_carries_the_tools_and_the_system_rules(monkeypatch):
    _keys(monkeypatch)
    captured = {}

    def fake_post(url, headers=None, payload=None, **kwargs):
        captured["url"] = url
        captured["payload"] = payload
        return {"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "1", "type": "function",
             "function": {"name": "open_app", "arguments": '{"target": "chrome"}'}}]}}]}

    monkeypatch.setattr(providers, "_post_json", fake_post)
    payload = tool_router.nvidia_transport(
        [{"role": "user", "content": "open chrome"}], TOOLS, "qwen/qwen4-35b-a3b")
    assert captured["url"].endswith("/chat/completions")
    assert "integrate.api.nvidia.com" in captured["url"]
    sent = captured["payload"]
    assert sent["tools"][0]["function"]["name"] == "open_app"
    assert "click_target" in sent["messages"][0]["content"]
    text, calls = tool_router.parse_openai_response(payload)
    assert calls and calls[0].name == "open_app"
    assert calls[0].arguments == {"target": "chrome"}


def test_a_nvidia_tool_call_becomes_an_action_the_window_can_approve(monkeypatch):
    _keys(monkeypatch)

    def fake_post(url, headers=None, payload=None, **kwargs):
        return {"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "1", "type": "function",
             "function": {"name": "open_app", "arguments": '{"target": "chrome"}'}}]}}]}

    monkeypatch.setattr(providers, "_post_json", fake_post)
    router = tool_router.ToolCallingRouter(inner=object())
    result = router.complete(
        "general", [{"role": "user", "content": "open chrome"}], TOOLS)
    assert router.last_provider == "nvidia-tools"
    assert result.tool_calls and result.tool_calls[0].name == "open_app"


def test_a_machine_with_no_key_at_all_still_falls_back_to_the_engine(monkeypatch):
    _keys(monkeypatch, nvidia=False, groq=False, gemini=False)

    class Inner:
        def complete(self, role, messages, tools):
            from app.brain.contracts import ModelResponse
            return ModelResponse(text="I have no key, sir.")

    router = tool_router.ToolCallingRouter(inner=Inner())
    result = router.complete("general", [{"role": "user", "content": "open chrome"}], TOOLS)
    assert result.text == "I have no key, sir."
