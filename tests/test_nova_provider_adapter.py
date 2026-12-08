from app.brain import BrainRequest, ModelRole, NOVABrain
from app.brain.provider_adapter import (
    NOVAEngineRouter, StructuredCodingRouter, TaskPlanningRouter,
)


class FakeEngine:
    def __init__(self):
        self.calls = []

    def respond(self, prompt, history=None):
        self.calls.append((prompt, history))
        return "gemini", "NOVA response"


def test_existing_provider_engine_is_reached_through_unified_brain():
    engine = FakeEngine()
    router = NOVAEngineRouter(
        history=[{"role": "user", "content": "earlier"}],
        engine_factory=lambda: engine,
    )
    result = NOVABrain(router).respond(
        BrainRequest("latest request", conversation_id="test")
    )
    assert result.status == "completed"
    assert result.text == "NOVA response"
    assert router.last_provider == "gemini"
    assert engine.calls == [
        ("latest request", [{"role": "user", "content": "earlier"}])
    ]


def test_adapter_does_not_expose_model_tools_to_the_legacy_provider():
    engine = FakeEngine()
    router = NOVAEngineRouter(engine_factory=lambda: engine)
    brain = NOVABrain(router)
    result = brain.respond(BrainRequest("hello"))
    assert result.status == "completed"
    assert result.text == "NOVA response"



def test_structured_coding_router_uses_coder_role_and_preserves_json_text():
    seen = []

    def generator(prompt):
        seen.append(prompt)
        return "coding-ensemble", '{"name":"demo","files":[]}'

    router = StructuredCodingRouter(generator=generator)
    brain = NOVABrain(router)
    result = brain.respond(
        BrainRequest("Return a JSON project specification.", channel="coding"),
        role=ModelRole.CODER,
    )
    assert result.status == "completed"
    assert result.text == '{"name":"demo","files":[]}'
    assert router.last_provider == "coding-ensemble"
    assert seen == ["Return a JSON project specification."]



def test_desktop_planner_adapter_preserves_validated_steps():
    from types import SimpleNamespace

    class FakePlanner:
        def plan_task(self, task):
            assert task == "Open Notepad"
            plan = SimpleNamespace(
                summary="Open Notepad",
                steps=[
                    SimpleNamespace(
                        action="open_app",
                        arguments={"target": "notepad"},
                        description="Open Notepad",
                    )
                ],
            )
            return "gemini", plan

    router = TaskPlanningRouter(engine_factory=FakePlanner)
    result = NOVABrain(router).respond(
        BrainRequest("Open Notepad", channel="desktop-task"),
        role=ModelRole.PLANNER,
    )
    assert result.status == "completed"
    assert router.last_provider == "gemini"
    assert '"action": "open_app"' in result.text
