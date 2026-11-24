"""NOVA's cloud-side task planner.

The planner proposes typed capabilities only. NOVA validates every argument
against a capability-specific schema and assigns execution/approval policy
itself. No step is executed by this module.
"""
import json
from typing import Any
from urllib.parse import urlsplit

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

# Each capability has a closed argument schema: (required keys, optional keys).
# Values are deliberately descriptive data, never executable command strings.
ARGUMENT_SCHEMAS = {
    "research": ({"query"}, set()),
    "create_presentation": ({"title", "brief"}, {"audience", "slide_count"}),
    "create_document": ({"title", "brief"}, {"format"}),
    "create_spreadsheet": ({"title", "brief"}, {"columns"}),
    "create_code_project": ({"project_name", "language", "description"}, {"features"}),
    "run_project_tests": ({"project_name"}, {"test_scope"}),
    "package_project": ({"project_name"}, {"output_format"}),
    "open_local_app": ({"app_name"}, set()),
    "install_local_software": ({"name"}, {"source"}),
    "change_local_files": ({"operation", "source_path", "destination_path"}, set()),
    "change_system_settings": ({"setting", "requested_value"}, set()),
    "send_message": ({"recipient", "message", "channel"}, set()),
    "publish_content": ({"platform", "content"}, {"destination"}),
    "submit_form": ({"url", "fields_summary"}, set()),
    "make_purchase": ({"item", "merchant", "budget"}, set()),
}

STRING_LIMITS = {
    "query": 3000, "title": 200, "brief": 5000, "audience": 300,
    "format": 40, "project_name": 100, "language": 40,
    "description": 3000, "test_scope": 500, "output_format": 40,
    "app_name": 100, "name": 150, "source": 500,
    "operation": 10, "source_path": 1000, "destination_path": 1000,
    "setting": 200, "requested_value": 300, "recipient": 300,
    "message": 5000, "channel": 40, "platform": 60, "content": 5000,
    "destination": 500, "url": 2000, "fields_summary": 2000,
    "item": 200, "merchant": 200,
}
LIST_LIMITS = {"columns": (30, 100), "features": (30, 300)}
MAX_STEPS = 12
MAX_ARGUMENT_BYTES = 8000


class PlanValidationError(ValueError):
    """Raised when a model-proposed task plan violates NOVA's schema/policy."""


def _validate_arguments(tool: str, arguments: Any, step_number: int) -> dict:
    if not isinstance(arguments, dict):
        raise PlanValidationError(f"Task step {step_number} arguments must be an object.")

    required, optional = ARGUMENT_SCHEMAS[tool]
    keys = set(arguments)
    if not required.issubset(keys) or not keys.issubset(required | optional):
        raise PlanValidationError(
            f"Task step {step_number} has missing or unsupported arguments for {tool}."
        )

    for key, value in arguments.items():
        if key in STRING_LIMITS:
            if (
                not isinstance(value, str) or not value.strip()
                or len(value) > STRING_LIMITS[key]
                or any(ord(char) < 32 and char not in "\\t" for char in value)
            ):
                raise PlanValidationError(
                    f"Task step {step_number} argument '{key}' must be a non-empty, plain-text string "
                    f"of at most {STRING_LIMITS[key]} characters."
                )
            if key == "url":
                parsed = urlsplit(value.strip())
                if (
                    parsed.scheme not in {"https", "http"} or not parsed.hostname
                    or parsed.username or parsed.password
                ):
                    raise PlanValidationError("Form URL must be a valid HTTP or HTTPS URL without embedded credentials.")
        elif key in LIST_LIMITS:
            max_items, max_length = LIST_LIMITS[key]
            if (
                not isinstance(value, list) or not value or len(value) > max_items
                or any(not isinstance(item, str) or not item.strip() or len(item) > max_length for item in value)
            ):
                raise PlanValidationError(
                    f"Task step {step_number} argument '{key}' must be a list of up to {max_items} short strings."
                )
        elif key == "slide_count":
            if type(value) is not int or not 1 <= value <= 100:
                raise PlanValidationError("Presentation slide_count must be an integer from 1 to 100.")
        elif key == "budget":
            if type(value) not in (int, float) or not 0 < value <= 1_000_000:
                raise PlanValidationError("Purchase budget must be a positive number no greater than 1,000,000.")

    if tool == "change_local_files" and arguments.get("operation") not in {"copy", "move"}:
        raise PlanValidationError("File operation must be 'copy' or 'move'.")
    return dict(arguments)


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
        validated_arguments = _validate_arguments(tool, arguments, index)
        try:
            encoded = json.dumps(validated_arguments, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError) as error:
            raise PlanValidationError(f"Task step {index} arguments are not valid JSON.") from error
        if len(encoded) > MAX_ARGUMENT_BYTES:
            raise PlanValidationError(f"Task step {index} arguments are too large.")

        policy = TOOL_POLICY[tool]
        validated.append({
            "id": index,
            "tool": tool,
            "description": " ".join(description.split()),
            "arguments": validated_arguments,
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
