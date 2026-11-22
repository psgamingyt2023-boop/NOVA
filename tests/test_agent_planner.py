import json

import pytest

from app.agent.planner import (
    ACTION_POLICIES,
    PlanValidationError,
    build_planner_prompt,
    parse_plan,
    plan_with_ai,
)


def _response(action="open_app", arguments=None):
    return json.dumps({
        "summary": "Open the requested app",
        "steps": [{
            "action": action,
            "arguments": arguments if arguments is not None else {"target": "notepad"},
            "description": "Open Notepad",
        }],
    })


def test_parser_accepts_allowlisted_app_and_sets_local_policy():
    plan = parse_plan(_response())
    assert plan.summary == "Open the requested app"
    assert plan.steps[0].action == "open_app"
    assert plan.steps[0].arguments == {"target": "notepad"}
    assert plan.steps[0].requires_approval is False


def test_model_cannot_downgrade_approval_for_focus():
    plan = parse_plan(_response("focus_window", {"title": "Untitled - Notepad"}))
    assert plan.steps[0].requires_approval is True


@pytest.mark.parametrize("bad", [
    "not json",
    "[]",
    '{"summary":"x","steps":[]}',
    '{"summary":"x","steps":[{"action":"run_shell","arguments":{"command":"whoami"},"description":"run"}]}',
    '{"summary":"x","steps":[{"action":"open_app","arguments":{"target":"cmd"},"description":"open"}]}',
    '{"summary":"x","steps":[{"action":"open_app","arguments":{"target":"notepad","extra":"x"},"description":"open"}]}',
    '{"summary":"x","steps":[{"action":"open_app","arguments":{"target":"notepad"},"description":"open","requires_approval":false}]}',
])
def test_parser_rejects_malformed_or_unsafe_plans(bad):
    with pytest.raises(PlanValidationError):
        parse_plan(bad)


def test_parser_rejects_more_than_twelve_steps():
    payload = {"summary": "Too many", "steps": [
        {"action": "list_windows", "arguments": {}, "description": "List windows"}
        for _ in range(13)
    ]}
    with pytest.raises(PlanValidationError):
        parse_plan(json.dumps(payload))


def test_prompt_does_not_offer_arbitrary_command_execution():
    prompt = build_planner_prompt("open notepad")
    assert "PowerShell" in prompt
    assert "arbitrary paths" in prompt
    assert "open_app" in prompt


def test_plan_with_ai_uses_injected_authorized_call_and_validates_result():
    calls = []
    def request(prompt):
        calls.append(prompt)
        return "gemini", _response()

    provider, plan = plan_with_ai("open notepad", request)
    assert provider == "gemini"
    assert len(plan.steps) == 1
    assert len(calls) == 1
