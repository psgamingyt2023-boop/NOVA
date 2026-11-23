"""NOVA's first cloud-side task planner.

The planner may propose only named capabilities. Approval requirements and
execution zones are assigned by server policy, never by the model.
"""
import json
from typing import Any

from nova_cloud.gateway import generate_plan_json, GatewayNotConfigured, GatewayRequestError


TOOL_POLICY = {
    "research": {"zone": "cloud_workspace", "approval": False},
    "create_presentation": {"zone": "cloud_workspace", "approval": False},
    "create_document": {"zone": "cloud_workspace", "approval": False},
    "create_spreadsheet": {"zone": "cloud_workspace", "approval": False},
    "create_code_project": {"zone": "cloud_workspace", "approval": False},
    "run_project_tests": {"zone": "cloud_workspace", "approval": False},
    "package_project": {"zone": "cloud_workspace", "approval": False},
    "open_local_app": {"zone": "local_device", "approval": False},
    "install_local_software": {"zone": "local_device", "approval": True},
    "change_local_files": {"zone": "local_device", "approval": True},
    "change_system_settings": {"zone": "local_device", "approval": True},
    "send_message": {"zone": "external_account", "approval": True},
    "publish_content": {"zone": "external_account", "approval": True},
    "submit_form": {"zone": "external_account", "approval": True},
    "make_purchase": {"zone": "external_account", "approval": True},
}

MAX_STEPS = 12
MAX_ARGUMENT_BYTES = 8000


class PlanValidationError(ValueError):
    """Raised when a model-proposed task plan violates NOVA's schema/policy."""


def validate_plan(raw: str, task: str) -> dict[str, Any]:
    try:
        payload = json.loads(str(raw))
    except (TypeError, json.JSONDecodeError) as error:
        raise PlanValidationError("NOVA could not validate the task plan.") from error

    if not isinstance(payload, dict) or set(payload) != {"summary", "steps"}:
        raise PlanValidationError("The task plan has an invalid structure.")
    summary = payload["summary"]
    steps = payload["steps"]
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 800:
        raise PlanValidationError("The task plan needs a concise summary.")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise PlanValidationError(f"The task plan must contain between 1 and {MAX_STEPS} steps.")

    validated = []
    for index, item in enumerate(steps, start=1):
        if not isinstance(item, dict) or set(item) != {"tool", "description", "arguments"}:
            raise PlanValidationError(f"Task step {index} has an invalid structure.")
        tool = item["tool"]
        description = item["description"]
        arguments = item["arguments"]
        if not isinstance(tool, str) or tool not in TOOL_POLICY:
            raise PlanValidationError(f"Task step {index} requested an unsupported capability.")
        if not isinstance(description, str) or not description.strip() or len(description) > 500:
            raise PlanValidationError(f"Task step {index} needs a short description.")
        if not isinstance(arguments, dict):
            raise PlanValidationError(f"Task step {index} arguments must be an object.")
        try:
            encoded = json.dumps(arguments, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError) as error:
            raise PlanValidationError(f"Task step {index} arguments are not valid JSON.") from error
        if len(encoded) > MAX_ARGUMENT_BYTES:
            raise PlanValidationError(f"Task step {index} arguments are too large.")

        policy = TOOL_POLICY[tool]
        validated.append({
            "id": index,
            "tool": tool,
            "description": " ".join(description.split()),
            "arguments": arguments,
            "execution_zone": policy["zone"],
            "approval_required": policy["approval"],
            "status": "proposed",
        })

    return {
        "goal": task,
        "summary": summary.strip(),
        "steps": validated,
        "execution_enabled": False,
        "notice": "This is a reviewed plan only. No computer, account, file, or external action has been executed.",
    }


def plan_task(task: str) -> dict[str, Any]:
    """Generate and locally validate a proposed task plan."""
    raw = generate_plan_json(task)
    return validate_plan(raw, task)
