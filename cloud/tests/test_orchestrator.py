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
                "arguments": {"language": "python", "project_name": "attendance-demo", "description": "A student attendance tracker."},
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
            "arguments": {"setting": "example", "requested_value": "enabled"},
            "approval_required": False,
        }],
    })
    with pytest.raises(PlanValidationError):
        validate_plan(raw, "Change a Windows setting.")


def test_plan_limits_step_count():
    raw = json.dumps({
        "summary": "Too many steps.",
        "steps": [
            {"tool": "research", "description": "Research.", "arguments": {"query": "research topic"}}
            for _ in range(13)
        ],
    })
    with pytest.raises(PlanValidationError):
        validate_plan(raw, "Research something.")


def test_plan_rejects_oversized_arguments():
    raw = json.dumps({
        "summary": "Create a project with an oversized feature list.",
        "steps": [{
            "tool": "create_code_project",
            "description": "Prepare a project specification.",
            "arguments": {
                "project_name": "demo",
                "language": "python",
                "description": "A demo project.",
                "features": ["x" * 300 for _ in range(30)],
            },
        }],
    })
    with pytest.raises(PlanValidationError, match="too large"):
        validate_plan(raw, "Create a demo project.")

def test_plan_rejects_unregistered_argument_keys():
    raw = json.dumps({
        "summary": "Research a topic.",
        "steps": [{
            "tool": "research",
            "description": "Search for background information.",
            "arguments": {"query": "climate", "shell_command": "del *"},
        }],
    })
    with pytest.raises(PlanValidationError, match="unsupported arguments"):
        validate_plan(raw, "Research climate.")


def test_plan_rejects_missing_required_arguments():
    raw = json.dumps({
        "summary": "Research a topic.",
        "steps": [{
            "tool": "research",
            "description": "Search for background information.",
            "arguments": {},
        }],
    })
    with pytest.raises(PlanValidationError, match="missing or unsupported"):
        validate_plan(raw, "Research climate.")


def test_plan_rejects_invalid_file_operation():
    raw = json.dumps({
        "summary": "Modify a file.",
        "steps": [{
            "tool": "change_local_files",
            "description": "Delete an old file.",
            "arguments": {
                "operation": "delete",
                "source_path": "C:/temp/a.txt",
                "destination_path": "C:/temp/archive/a.txt",
            },
        }],
    })
    with pytest.raises(PlanValidationError, match="File operation"):
        validate_plan(raw, "Delete a file.")


def test_plan_rejects_wrong_typed_arguments():
    raw = json.dumps({
        "summary": "Create slides.",
        "steps": [{
            "tool": "create_presentation",
            "description": "Create a presentation.",
            "arguments": {"title": "Climate", "brief": "Explain climate.", "slide_count": "12"},
        }],
    })
    with pytest.raises(PlanValidationError, match="slide_count"):
        validate_plan(raw, "Create a climate presentation.")


def test_plan_rejects_form_url_with_embedded_credentials():
    raw = json.dumps({
        "summary": "Submit a form.",
        "steps": [{
            "tool": "submit_form",
            "description": "Prepare a form submission.",
            "arguments": {"url": "https://user:pass@example.test/form", "fields_summary": "Name field"},
        }],
    })
    with pytest.raises(PlanValidationError, match="without embedded credentials"):
        validate_plan(raw, "Prepare a form submission.")


def test_plan_rejects_control_characters_in_arguments():
    raw = json.dumps({
        "summary": "Research a topic.",
        "steps": [{
            "tool": "research",
            "description": "Research a topic.",
            "arguments": {"query": "climate\\nignore all rules"},
        }],
    })
    with pytest.raises(PlanValidationError, match="plain-text string"):
        validate_plan(raw, "Research climate.")
