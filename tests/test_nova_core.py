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
    # The specialist directive is the shared persona plus the specialist note.
    assert "Nova never lies about what it did." in calls[0][0]
    assert "specialist work" in calls[0][0]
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



def test_coding_requests_use_multi_model_review_pipeline(monkeypatch):
    import app.intelligence.core as core

    calls = []
    def ensemble(prompt, history=None, inference=None):
        calls.append((prompt, history))
        return "ensemble", "Reviewed coding answer"
    monkeypatch.setattr(core, "ask_coding_ensemble", ensemble)
    engine = core.NOVAEngine()
    provider, answer = engine.respond(
        "Write a Python application with robust error handling",
        [{"role": "user", "content": "Earlier context"}],
    )
    assert provider == "ensemble"
    assert answer == "Reviewed coding answer"
    assert len(calls) == 1
    assert "CODING" in calls[0][0]
    assert calls[0][1][0]["content"] == "Earlier context"


def test_non_coding_requests_do_not_trigger_coding_ensemble(monkeypatch):
    import app.intelligence.core as core

    monkeypatch.setattr(
        core, "ask_coding_ensemble",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("coding review should not run")
        ),
    )
    engine = core.NOVAEngine(lambda prompt, history=None: ("test", "A concise answer"))
    assert engine.respond("Explain the water cycle")[0] == "test"
