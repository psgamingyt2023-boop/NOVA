import json

import pytest

from nova_cloud.orchestrator import PlanValidationError, validate_plan


def test_plan_policy_is_assigned_by_nova_not_model():
    raw = json.dumps({
        "summary": "Create a tested project, then install an optional local editor.",
        "steps": [
            {
                "tool": "create_code_project",
                "description": "Generate the project in an isolated cloud workspace.",
                "arguments": {"language": "python", "project_name": "attendance-demo"},
            },
            {
                "tool": "install_local_software",
                "description": "Install an editor on the user's computer.",
                "arguments": {"name": "Example Editor"},
            },
        ],
    })

    plan = validate_plan(raw, "Build an attendance app.")
    assert plan["execution_enabled"] is False
    assert plan["steps"][0]["execution_zone"] == "cloud_workspace"
    assert plan["steps"][0]["approval_required"] is False
    assert plan["steps"][1]["execution_zone"] == "local_device"
    assert plan["steps"][1]["approval_required"] is True
    assert all(step["status"] == "proposed" for step in plan["steps"])


def test_plan_rejects_unregistered_capabilities():
    raw = json.dumps({
        "summary": "Run an arbitrary command.",
        "steps": [{
            "tool": "execute_shell",
            "description": "Run the command.",
            "arguments": {"command": "echo hello"},
        }],
    })
    with pytest.raises(PlanValidationError):
        validate_plan(raw, "Run a command.")


def test_plan_rejects_model_supplied_approval_override():
    raw = json.dumps({
        "summary": "Change system settings.",
        "steps": [{
            "tool": "change_system_settings",
            "description": "Change a setting.",
            "arguments": {"setting": "example"},
            "approval_required": False,
        }],
    })
    with pytest.raises(PlanValidationError):
        validate_plan(raw, "Change a Windows setting.")


def test_plan_limits_step_count():
    raw = json.dumps({
        "summary": "Too many steps.",
        "steps": [
            {"tool": "research", "description": "Research.", "arguments": {}}
            for _ in range(13)
        ],
    })
    with pytest.raises(PlanValidationError):
        validate_plan(raw, "Research something.")


def test_plan_rejects_non_json_arguments():
    raw = json.dumps({
        "summary": "Bad arguments.",
        "steps": [{
            "tool": "research",
            "description": "Research.",
            "arguments": {"payload": "x" * 9000},
        }],
    })
    with pytest.raises(PlanValidationError):
        validate_plan(raw, "Research something.")
