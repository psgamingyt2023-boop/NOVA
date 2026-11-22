from app.intelligence.core import NOVAEngine


def test_local_greeting_does_not_call_specialist():
    calls = []
    engine = NOVAEngine(lambda *a, **k: calls.append((a, k)))
    provider, answer = engine.respond("Hey NOVA")
    assert provider == "local"
    assert "Sir" in answer
    assert calls == []


def test_local_help_does_not_call_specialist():
    engine = NOVAEngine(lambda *a, **k: (_ for _ in ()).throw(AssertionError("no model call")))
    provider, answer = engine.respond("what can you do")
    assert provider == "local"
    assert "safety-checked" in answer


def test_complex_request_is_orchestrated_by_nova_core():
    calls = []
    def inference(prompt, history=None):
        calls.append((prompt, history))
        return "engine-a", "A useful answer, Sir."
    engine = NOVAEngine(inference)
    provider, answer = engine.respond("Explain how DNS works", [{"role": "user", "content": "Earlier"}])
    assert provider == "engine-a"
    assert answer == "A useful answer, Sir."
    assert "NOVA CORE CONTROL" in calls[0][0]
    assert calls[0][1][0]["content"] == "Earlier"


def test_empty_specialist_response_is_rejected():
    engine = NOVAEngine(lambda *a, **k: ("engine", "  "))
    try:
        engine.respond("Explain a complex topic")
    except RuntimeError as error:
        assert "empty response" in str(error)
    else:
        raise AssertionError("empty response must be rejected")


def test_response_length_is_bounded():
    engine = NOVAEngine(lambda *a, **k: ("engine", "x" * 30000))
    _, answer = engine.respond("Explain a complex topic")
    assert len(answer) <= 24001
