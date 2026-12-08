from app.brain import (
    BrainRequest, ModelResponse, ModelRole, NOVABrain, Risk, ToolCall, ToolSpec,
)
from app.brain.orchestrator import ToolRegistry


class FakeRouter:
    def __init__(self, responses):
        self.responses = list(responses)
        self.roles = []

    def complete(self, role, messages, tools):
        self.roles.append(role)
        return self.responses.pop(0)


def _validator(arguments):
    if set(arguments) != {"target"} or arguments["target"] != "notepad":
        raise ValueError("target is not allowlisted")
    return {"target": "notepad"}


def test_one_nova_identity_and_short_term_conversation():
    router = FakeRouter([ModelResponse(text="Hello from NOVA.")])
    brain = NOVABrain(router)
    result = brain.respond(BrainRequest("hello", conversation_id="chat-a"))
    assert result.status == "completed"
    assert result.text == "Hello from NOVA."
    assert router.roles == [ModelRole.PRIMARY]


def test_read_only_registered_tool_runs_and_returns_to_model():
    calls = []
    registry = ToolRegistry()
    registry.register(ToolSpec(
        "open_status", "Read a status value.", Risk.READ_ONLY,
        lambda args: args, lambda **kwargs: calls.append(kwargs) or {"ok": True},
    ))
    router = FakeRouter([
        ModelResponse(tool_calls=(ToolCall("c1", "open_status", {"item": "battery"}),)),
        ModelResponse(text="Battery status checked."),
    ])
    result = NOVABrain(router, registry).respond(BrainRequest("check battery"))
    assert result.status == "completed"
    assert calls == [{"item": "battery"}]


def test_non_read_only_tool_waits_for_explicit_approval():
    calls = []
    registry = ToolRegistry()
    registry.register(ToolSpec(
        "type_text", "Type reviewed text.", Risk.SENSITIVE,
        _validator, lambda **kwargs: calls.append(kwargs) or "typed",
    ))
    router = FakeRouter([
        ModelResponse(tool_calls=(ToolCall("c2", "type_text", {"target": "notepad"}),)),
    ])
    result = NOVABrain(router, registry).respond(BrainRequest("type something"))
    assert result.status == "approval_required"
    assert calls == []
    assert len(result.pending_approvals) == 1
    assert router.responses == []


def test_approved_tool_runs_only_for_exact_call_id():
    calls = []
    registry = ToolRegistry()
    registry.register(ToolSpec(
        "type_text", "Type reviewed text.", Risk.SENSITIVE,
        _validator, lambda **kwargs: calls.append(kwargs) or "typed",
    ))
    router = FakeRouter([
        ModelResponse(tool_calls=(ToolCall("c3", "type_text", {"target": "notepad"}),)),
        ModelResponse(text="Approved action completed."),
    ])
    result = NOVABrain(router, registry).respond(
        BrainRequest("type something"), approved_call_ids=frozenset({"c3"})
    )
    assert result.status == "completed"
    assert calls == [{"target": "notepad"}]


def test_unregistered_tool_never_executes():
    router = FakeRouter([
        ModelResponse(tool_calls=(ToolCall("c4", "run_shell", {"command": "anything"}),)),
        ModelResponse(text="That capability is unavailable."),
    ])
    result = NOVABrain(router).respond(BrainRequest("do a command"))
    assert result.status == "completed"
    assert any(event["type"] == "tool_rejected" for event in result.events)


def test_stop_prevents_model_call():
    router = FakeRouter([ModelResponse(text="should not run")])
    brain = NOVABrain(router)
    brain.stop()
    result = brain.respond(BrainRequest("do work"))
    assert result.status == "stopped"
    assert router.roles == []
