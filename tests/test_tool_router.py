"""Tool calling must translate the transcript correctly and fail safe."""
import pytest

from app.brain.contracts import ModelResponse, ModelRole
from app.brain.tool_router import (
    ToolCallingRouter, _contents, _declarations, _openai_messages, _openai_tools,
    groq_transport, looks_actionable, parse_gemini_response, parse_openai_response,
)
from app.intelligence import providers


def test_action_gate_only_passes_action_shaped_requests():
    assert looks_actionable("Nova, list the windows that are open")
    assert looks_actionable("open notepad")
    assert looks_actionable("check ipconfig for me")
    assert not looks_actionable("How are you today?")
    assert not looks_actionable("")


def test_contents_translate_tool_calls_and_results():
    contents = _contents([
        {"role": "system", "content": "identity"},
        {"role": "user", "content": "list windows"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "name": "list_windows", "arguments": {}}]},
        {"role": "tool", "tool_call_id": "c1", "name": "list_windows",
         "content": '["Notepad"]'},
    ])
    assert [item["role"] for item in contents] == ["user", "model", "user"]
    assert contents[1]["parts"][0]["functionCall"]["name"] == "list_windows"
    assert contents[2]["parts"][0]["functionResponse"]["name"] == "list_windows"
    assert "Notepad" in contents[2]["parts"][0]["functionResponse"]["response"]["result"]


def test_consecutive_same_role_turns_are_merged():
    contents = _contents([
        {"role": "user", "content": "one"},
        {"role": "user", "content": "two"},
    ])
    assert len(contents) == 1
    assert len(contents[0]["parts"]) == 2


def test_declarations_carry_the_argument_schema():
    declarations = _declarations([
        {"name": "open_app", "description": "Open an app", "risk": "reversible",
         "parameters": {"type": "object", "properties": {"target": {"type": "string"}}}},
    ])
    assert declarations[0]["name"] == "open_app"
    assert declarations[0]["parameters"]["properties"]["target"]["type"] == "string"


def test_parse_gemini_response_returns_text_and_calls():
    payload = {"candidates": [{"content": {"parts": [
        {"text": "Checking."},
        {"functionCall": {"name": "list_windows", "args": {}}},
    ]}}]}
    text, calls = parse_gemini_response(payload)
    assert text == "Checking."
    assert calls[0].name == "list_windows"
    assert calls[0].call_id.startswith("call_")


class FakeInner:
    def __init__(self):
        self.calls = 0

    def complete(self, role, messages, tools):
        self.calls += 1
        return ModelResponse(text="inner answer")


def test_router_falls_back_to_the_engine_without_a_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    inner = FakeInner()
    router = ToolCallingRouter(inner=inner)
    response = router.complete(ModelRole.PRIMARY,
                               [{"role": "user", "content": "list the windows"}],
                               [{"name": "list_windows", "description": "d"}])
    assert response.text == "inner answer"
    assert inner.calls == 1


def test_router_skips_the_tool_call_for_ordinary_chat(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    called = []

    def transport(messages, tools, model):
        called.append(model)
        return {"candidates": [{"content": {"parts": [{"text": "hi"}]}}]}

    inner = FakeInner()
    router = ToolCallingRouter(inner=inner, transport=transport)
    response = router.complete(ModelRole.PRIMARY,
                               [{"role": "user", "content": "How are you?"}],
                               [{"name": "list_windows", "description": "d"}])
    assert response.text == "inner answer"
    assert called == []


def test_router_returns_tool_calls_for_an_action_request(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    def transport(messages, tools, model):
        return {"candidates": [{"content": {"parts": [
            {"functionCall": {"name": "list_windows", "args": {}}}]}}]}

    router = ToolCallingRouter(inner=FakeInner(), transport=transport)
    response = router.complete(ModelRole.PRIMARY,
                               [{"role": "user", "content": "list the windows"}],
                               [{"name": "list_windows", "description": "d"}])
    assert response.tool_calls[0].name == "list_windows"
    assert router.last_used_tools is True


def test_router_finishes_the_turn_after_a_tool_result(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    seen = {}

    def transport(messages, tools, model):
        seen["contents"] = _contents(messages)
        return {"candidates": [{"content": {"parts": [{"text": "Two windows are open, Sir."}]}}]}

    router = ToolCallingRouter(inner=FakeInner(), transport=transport)
    response = router.complete(
        ModelRole.PRIMARY,
        [
            {"role": "user", "content": "list the windows"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "name": "list_windows", "arguments": {}}]},
            {"role": "tool", "tool_call_id": "c1", "name": "list_windows",
             "content": '["Notepad","Settings"]'},
        ],
        [{"name": "list_windows", "description": "d"}],
    )
    assert response.text == "Two windows are open, Sir."
    assert response.tool_calls == ()
    assert seen["contents"][-1]["parts"][0]["functionResponse"]["name"] == "list_windows"


def test_router_falls_back_when_the_provider_errors(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    def transport(messages, tools, model):
        raise providers.ProviderRequestError("HTTP 429 from the model API")

    inner = FakeInner()
    router = ToolCallingRouter(inner=inner, transport=transport)
    response = router.complete(ModelRole.PRIMARY,
                               [{"role": "user", "content": "list the windows"}],
                               [{"name": "list_windows", "description": "d"}])
    assert response.text == "inner answer"
    assert inner.calls == 1


def test_brain_executes_a_read_only_tool_and_answers(monkeypatch):
    """The whole path: router returns a call, NOVABrain runs it, router finishes."""
    from app.brain import BrainRequest, NOVABrain
    from app.brain.desktop_tools import build_desktop_registry

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    calls = []

    def transport(messages, tools, model):
        if any(message.get("role") == "tool" for message in messages):
            return {"candidates": [{"content": {"parts": [
                {"text": "Notepad is open, Sir."}]}}]}
        return {"candidates": [{"content": {"parts": [
            {"functionCall": {"name": "list_windows", "args": {}}}]}}]}

    class Inner:
        def complete(self, role, messages, tools):
            return ModelResponse(text="inner")

    from app.platform import desktop_automation
    monkeypatch.setattr(desktop_automation, "list_visible_windows",
                        lambda: calls.append("listed") or ["Notepad"])

    router = ToolCallingRouter(inner=Inner(), transport=transport)
    brain = NOVABrain(router, tools=build_desktop_registry(include_actions=False))
    result = brain.respond(BrainRequest("Nova, list the open windows", conversation_id="t"))

    assert result.status == "completed"
    assert result.text == "Notepad is open, Sir."
    assert calls == ["listed"]
    assert any(event["type"] == "tool_completed" for event in result.events)


def test_openai_messages_carry_tool_calls_and_results():
    messages = _openai_messages([
        {"role": "system", "content": "identity"},
        {"role": "user", "content": "list windows"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "name": "list_windows", "arguments": {}}]},
        {"role": "tool", "tool_call_id": "c1", "name": "list_windows",
         "content": '["Notepad"]'},
    ])
    assert [item["role"] for item in messages] == ["user", "assistant", "tool"]
    assert messages[1]["tool_calls"][0]["function"]["name"] == "list_windows"
    assert messages[1]["tool_calls"][0]["function"]["arguments"] == "{}"
    assert messages[2]["tool_call_id"] == "c1"
    assert "Notepad" in messages[2]["content"]


def test_openai_tools_use_the_function_wrapper_and_a_schema():
    specs = _openai_tools([
        {"name": "open_app", "description": "Open an app",
         "parameters": {"type": "object", "properties": {"target": {"type": "string"}}}},
        {"name": "list_windows", "description": "List windows"},
    ])
    assert specs[0]["type"] == "function"
    assert specs[0]["function"]["name"] == "open_app"
    assert specs[0]["function"]["parameters"]["properties"]["target"]["type"] == "string"
    assert specs[1]["function"]["parameters"] == {"type": "object", "properties": {}}


def test_parse_openai_response_returns_text_and_calls():
    payload = {"choices": [{"message": {
        "content": "Checking, Sir.",
        "tool_calls": [{"id": "call_abc", "type": "function", "function": {
            "name": "list_windows", "arguments": '{"all": true}'}}],
    }}]}
    text, calls = parse_openai_response(payload)
    assert text == "Checking, Sir."
    assert calls[0].call_id == "call_abc"
    assert calls[0].name == "list_windows"
    assert calls[0].arguments == {"all": True}


def test_parse_openai_response_survives_broken_arguments():
    payload = {"choices": [{"message": {"content": "", "tool_calls": [
        {"id": "c9", "function": {"name": "open_app", "arguments": "{not json"}}]}}]}
    text, calls = parse_openai_response(payload)
    assert text == ""
    assert calls[0].name == "open_app"
    assert calls[0].arguments == {}


def test_groq_transport_posts_an_openai_shaped_request(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-test")
    captured = {}

    def fake_post(url, headers, payload, timeout=35):
        captured.update(url=url, headers=headers, payload=payload)
        return {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(providers, "_post_json", fake_post)
    groq_transport([{"role": "user", "content": "list the windows"}],
                   [{"name": "list_windows", "description": "d"}],
                   "openai/gpt-oss-120b")

    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer groq-test"
    assert captured["payload"]["model"] == "openai/gpt-oss-120b"
    assert captured["payload"]["messages"][0]["role"] == "system"
    assert captured["payload"]["tools"][0]["type"] == "function"
    assert captured["payload"]["tool_choice"] == "auto"
    assert captured["payload"]["reasoning_effort"] == "low"


def test_groq_transport_needs_a_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(providers, "get_secret", lambda name: None)
    with pytest.raises(providers.ProviderNotConfigured):
        groq_transport([{"role": "user", "content": "hi"}], [{"name": "t"}], "openai/gpt-oss-120b")


def test_router_uses_groq_when_its_key_is_configured(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-test")
    captured = {}

    def fake_post(url, headers, payload, timeout=35):
        captured["url"] = url
        return {"choices": [{"message": {"content": "", "tool_calls": [
            {"id": "call_1", "function": {"name": "list_windows", "arguments": "{}"}}]}}]}

    monkeypatch.setattr(providers, "_post_json", fake_post)
    router = ToolCallingRouter(inner=FakeInner())
    response = router.complete(ModelRole.PRIMARY,
                               [{"role": "user", "content": "list the windows"}],
                               [{"name": "list_windows", "description": "d"}])
    assert captured["url"].startswith("https://api.groq.com/openai/v1")
    assert response.tool_calls[0].name == "list_windows"
    assert router.last_provider == "groq-tools"


def test_router_still_uses_gemini_when_only_gemini_is_configured(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(providers, "get_secret",
                        lambda name: "test-key" if name == "GEMINI_API_KEY" else None)
    seen = {}

    def fake_post(url, headers, payload, timeout=35):
        seen["url"] = url
        return {"candidates": [{"content": {"parts": [{"text": "hi, Sir."}]}}]}

    monkeypatch.setattr(providers, "_post_json", fake_post)
    router = ToolCallingRouter(inner=FakeInner())
    response = router.complete(ModelRole.PRIMARY,
                               [{"role": "user", "content": "list the windows"}],
                               [{"name": "list_windows", "description": "d"}])
    assert "generativelanguage.googleapis.com" in seen["url"]
    assert response.text == "hi, Sir."
    assert router.last_provider == "gemini"
