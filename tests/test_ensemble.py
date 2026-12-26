"""The multi-model ensemble: a real gate, a real reviewer, and no vote on truth.

The tests here prove the parts that can be proved without a key: the gate keeps
trivial turns on one model, the fan-out really runs in parallel and really counts
its calls, a capped provider is dropped rather than retried into the ground, the
reviewer picks with a reason, and the result can never claim the work is verified.
"""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from app.intelligence import ensemble as ens


# ------------------------------------------------------------------- gate
def test_the_gate_keeps_small_talk_on_one_model():
    assert ens.difficulty("hello") < ens.DEFAULT_THRESHOLD
    assert ens.difficulty("thanks!") < ens.DEFAULT_THRESHOLD
    assert ens.is_hard("hello") is False
    assert ens.is_hard("what time is it") is False


def test_the_gate_lets_real_work_through():
    hard = ("Refactor the checkout module so the failing test passes. Compare both "
            "approaches, keep the public API, and prove the change with the suite. "
            "```python\nprint(1)\n```")
    assert ens.difficulty(hard) >= ens.DEFAULT_THRESHOLD
    assert ens.is_hard(hard) is True


def test_the_gate_is_deterministic():
    text = "debug the failing test in the repo and explain the root cause"
    assert ens.difficulty(text) == ens.difficulty(text)


def test_fan_out_needs_a_second_key_and_the_setting(monkeypatch):
    engine = ens.Ensemble(candidates=lambda: [("groq", "m1")])
    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "hard")
    assert engine.should_fan_out("refactor this module", 1) is False

    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "off")
    assert engine.should_fan_out("refactor this module", 3) is False

    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "always")
    assert engine.should_fan_out("hi", 2) is True

    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "hard")
    assert engine.should_fan_out("hi", 3) is False
    assert engine.should_fan_out("debug the failing test in the module", 3) is True


def test_an_unknown_mode_falls_back_to_the_default(monkeypatch):
    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "sometimes")
    assert ens.mode() == ens.DEFAULT_MODE == "hard"


# --------------------------------------------------------------- the calls
def _recorder(answers, delay=0.0):
    calls = []

    def ask(provider, model, prompt, history):
        calls.append((provider, model))
        if delay:
            import time
            time.sleep(delay)
        value = answers.get(provider)
        if isinstance(value, Exception):
            raise value
        return value

    return ask, calls


def test_a_hard_turn_fans_out_in_parallel_then_reviews(monkeypatch):
    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "hard")
    ask, calls = _recorder({"groq": "groq answer", "gemini": "gemini answer",
                            "openrouter": "openrouter answer"}, delay=0.05)
    review = lambda prompt: json.dumps({"choice": 2, "reason": "it names the failing test"})  # noqa: E731
    engine = ens.Ensemble(
        ask=ask, reviewer=review,
        candidates=lambda: [("groq", "g1"), ("gemini", "ge1"), ("openrouter", "or1")],
        budget=ens.CallBudget(max_calls=4, max_per_minute=10),
    )
    import time
    # Concurrency is proven by when the calls started, not by a wall-clock bound: a
    # loaded CI runner adds jitter that has nothing to do with the code, and this test
    # used to fail on Windows for exactly that reason.
    starts = []
    inner_ask = ask

    def timed_ask(*args, **kwargs):
        starts.append(time.monotonic())
        return inner_ask(*args, **kwargs)

    engine = ens.Ensemble(
        ask=timed_ask, reviewer=review,
        candidates=lambda: [("groq", "g1"), ("gemini", "ge1"), ("openrouter", "or1")],
        budget=ens.CallBudget(max_calls=4, max_per_minute=10),
    )
    result = engine.answer("Refactor the module and make the failing test pass")

    assert sorted(calls) == [("gemini", "ge1"), ("groq", "g1"), ("openrouter", "or1")]
    assert result.chosen == "gemini"
    assert result.answer == "gemini answer"
    assert "failing test" in result.reason
    assert result.calls == 4                      # three candidates plus one review
    # The three candidates started inside one call's own duration, which only happens
    # if they ran together.
    assert len(starts) == 3
    assert max(starts) - min(starts) < 0.05
    assert "Chosen gemini" in result.note
    assert "4 calls" in result.note
    assert "Not verified here" in result.note


def test_a_capped_provider_is_dropped_not_retried(monkeypatch):
    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "hard")
    ask, calls = _recorder({"groq": RuntimeError("HTTP 429: rate limit"),
                            "gemini": "gemini answer"})
    engine = ens.Ensemble(
        ask=ask, candidates=lambda: [("groq", "g1"), ("gemini", "ge1")],
        reviewer=lambda prompt: '{"choice": 1, "reason": "the only answer"}',
        budget=ens.CallBudget(max_calls=4, max_per_minute=10),
    )
    result = engine.answer("debug the failing test in this repo")
    assert result.answer == "gemini answer"
    assert result.chosen == "gemini"
    assert len([c for c in calls if c[0] == "groq"]) == 1     # asked once, then dropped
    assert "groq (failed)" in result.note


def test_every_model_failing_is_reported_not_hidden(monkeypatch):
    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "hard")
    ask, _ = _recorder({"groq": RuntimeError("HTTP 500"), "gemini": RuntimeError("timeout")})
    engine = ens.Ensemble(ask=ask, candidates=lambda: [("groq", "g"), ("gemini", "ge")],
                         budget=ens.CallBudget(max_calls=4))
    result = engine.answer("refactor the checkout module and prove it with tests")
    assert result.answer == ""
    assert result.degraded == "all candidates failed"
    assert "Every model failed" in result.note
    assert result.verified is False


def test_the_call_budget_bounds_a_turn(monkeypatch):
    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "hard")
    ask, calls = _recorder({"groq": "a", "gemini": "b", "openrouter": "c"})
    engine = ens.Ensemble(
        ask=ask, candidates=lambda: [("groq", "g"), ("gemini", "ge"),
                                     ("openrouter", "or")],
        reviewer=lambda prompt: '{"choice": 1, "reason": "fine"}',
        budget=ens.CallBudget(max_calls=2, max_per_minute=10),
    )
    result = engine.answer("refactor the module and make the failing test pass")
    assert len(calls) == 2                        # the budget stopped the third
    assert "no budget" in result.note
    assert result.calls == 2                      # nothing left for a review either


def test_one_key_degrades_to_a_single_call(monkeypatch):
    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "hard")
    ask, calls = _recorder({"groq": "one answer"})
    engine = ens.Ensemble(ask=ask, candidates=lambda: [("groq", "g")])
    result = engine.answer("refactor the module and make the failing test pass")
    assert calls == [("groq", "g")]
    assert result.answer == "one answer"
    assert result.calls == 1
    assert "One model: groq" in result.note


def test_a_trivial_turn_never_fans_out(monkeypatch):
    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "hard")
    ask, calls = _recorder({"groq": "hi sir", "gemini": "hello sir"})
    engine = ens.Ensemble(ask=ask, candidates=lambda: [("groq", "g"), ("gemini", "ge")])
    result = engine.answer("hello")
    assert calls == [("groq", "g")]
    assert result.reason == "not hard enough to fan out"


def test_an_unreadable_review_falls_back_and_says_so(monkeypatch):
    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "hard")
    ask, _ = _recorder({"groq": "short", "gemini": "a much longer and fuller answer"})
    engine = ens.Ensemble(
        ask=ask, candidates=lambda: [("groq", "g"), ("gemini", "ge")],
        reviewer=lambda prompt: "I think the second one is better, no JSON here",
        budget=ens.CallBudget(max_calls=4, max_per_minute=10),
    )
    result = engine.answer("debug the failing test in this repository")
    assert result.answer == "a much longer and fuller answer"
    assert "could not be read" in result.reason


def test_the_minute_window_caps_a_burst():
    now = [0.0]
    budget = ens.CallBudget(max_calls=99, max_per_minute=3,
                            window_seconds=60, clock=lambda: now[0])
    assert [budget.take() for _ in range(3)] == [True, True, True]
    assert budget.take() is False
    now[0] = 61.0
    assert budget.take() is True


def test_a_result_can_never_claim_the_work_is_verified(monkeypatch):
    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "hard")
    ask, _ = _recorder({"groq": "a", "gemini": "b"})
    engine = ens.Ensemble(
        ask=ask, candidates=lambda: [("groq", "g"), ("gemini", "ge")],
        reviewer=lambda prompt: '{"choice": 1, "reason": "closest to the request"}',
        budget=ens.CallBudget(max_calls=4, max_per_minute=10),
    )
    result = engine.answer("refactor the module and make the failing test pass")
    assert result.verified is False
    assert result.status == "proposed"
    # There is no field a model could fill in to declare success.
    assert not hasattr(result, "success")
    assert not hasattr(result, "passed")


def test_the_note_travels_for_the_ui_and_the_audit_log(monkeypatch):
    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "hard")
    ask, _ = _recorder({"groq": "a", "gemini": "b"})
    engine = ens.Ensemble(
        ask=ask, candidates=lambda: [("groq", "g"), ("gemini", "ge")],
        reviewer=lambda prompt: '{"choice": 2, "reason": "it answered the actual question"}',
        budget=ens.CallBudget(max_calls=4, max_per_minute=10),
    )
    result = engine.answer("debug the failing test in the repository")
    assert ens.last_note() == result.note
    assert "Chosen gemini: it answered the actual question" in ens.last_note()
    assert ens.last_result() is result


def test_the_brain_uses_the_ensemble_only_when_it_is_on(monkeypatch):
    from app.intelligence import core

    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "off")
    assert ens.answer_if_enabled("refactor the module and prove it") is None

    monkeypatch.setenv("NOVA_ENSEMBLE_MODE", "hard")
    monkeypatch.setattr(ens, "available_candidates",
                        lambda: [("groq", "g"), ("gemini", "ge")])
    ask, _ = _recorder({"groq": "a", "gemini": "b"})
    monkeypatch.setattr(ens, "_ask", ask)
    proposal = ens.answer_if_enabled("refactor the module and make the failing test pass")
    assert proposal is not None and proposal.answer in {"a", "b"}
    assert proposal.verified is False
