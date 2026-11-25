"""Desktop client for explicit NOVA Cloud task planning and approval."""
import json
import re
import urllib.parse

from PySide6.QtCore import QThread, Signal

from app.intelligence.cloud_deliveries import CloudDeliveryError, _cloud_config, _request


class CloudTaskError(RuntimeError):
    pass


def _json_request(base, token, path, method="GET", body=None):
    try:
        raw = _request(base, token, path, method=method, body=body, max_bytes=2_000_000)
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, CloudDeliveryError) as error:
        raise CloudTaskError(str(error)) from error
    if not isinstance(payload, dict):
        raise CloudTaskError("NOVA Cloud returned an invalid task response.")
    return payload


def prepare_cloud_task(goal):
    if not isinstance(goal, str) or not goal.strip() or len(goal) > 4000:
        raise CloudTaskError("Describe the task in 1 to 4,000 characters.")
    base, token = _cloud_config()
    # Planning is model-backed and may incur usage costs. The UI asks the user
    # before invoking this operation.
    plan = _json_request(base, token, "/v1/plan", method="POST", body={"task": goal.strip()})
    if not isinstance(plan.get("summary"), str) or not isinstance(plan.get("steps"), list):
        raise CloudTaskError("NOVA Cloud returned a plan with an invalid structure.")
    if len(plan["steps"]) != 1 or plan["steps"][0].get("tool") != "create_code_project":
        raise CloudTaskError(
            "The current cloud worker supports one code-project starter step per task. "
            "Other capabilities and multi-step projects are not enabled yet."
        )
    task = _json_request(base, token, "/v1/tasks", method="POST", body={"goal": goal.strip()})
    task_id = task.get("id", "")
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", str(task_id)):
        raise CloudTaskError("NOVA Cloud did not return a valid task identifier.")
    review = _json_request(
        base,
        token,
        f"/v1/tasks/{task_id}/plan",
        method="POST",
        body={"plan": {"summary": plan["summary"], "steps": plan["steps"]}},
    )
    if not isinstance(review.get("plan_hash"), str) or len(review["plan_hash"]) != 64:
        raise CloudTaskError("NOVA Cloud did not return a valid reviewed plan hash.")
    return {"task": task, "review": review}


def approve_cloud_task(task_id, plan_hash):
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", str(task_id)):
        raise CloudTaskError("Invalid cloud task identifier.")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", str(plan_hash)):
        raise CloudTaskError("Invalid reviewed plan hash.")
    base, token = _cloud_config()
    return _json_request(
        base,
        token,
        f"/v1/tasks/{task_id}/approve",
        method="POST",
        body={"plan_hash": plan_hash},
    )


class CloudTaskWorker(QThread):
    prepared = Signal(dict)
    approved = Signal(dict)
    failed = Signal(str)

    def __init__(self, operation, goal=None, task_id=None, plan_hash=None, parent=None):
        super().__init__(parent)
        self.operation = operation
        self.goal = goal
        self.task_id = task_id
        self.plan_hash = plan_hash

    def run(self):
        try:
            if self.operation == "prepare":
                self.prepared.emit(prepare_cloud_task(self.goal))
            elif self.operation == "approve":
                self.approved.emit(approve_cloud_task(self.task_id, self.plan_hash))
            else:
                raise CloudTaskError("Unknown cloud task operation.")
        except Exception as error:
            self.failed.emit(str(error))
