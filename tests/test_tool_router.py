"""Tool calling must translate the transcript correctly and fail safe."""
import pytest

from app.brain.contracts import ModelResponse, ModelRole
from app.brain.tool_router import (
    ToolCallingRouter, _contents, _declarations, looks_actionable, parse_gemini_response,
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
