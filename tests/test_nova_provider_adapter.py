from app.brain import BrainRequest, NOVABrain
from app.brain.provider_adapter import NOVAEngineRouter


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
