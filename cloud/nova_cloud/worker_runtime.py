"""Lease-checked runtime for the small set of implemented workspace tools.

This runtime executes only registered typed handlers. It does not accept shell
commands, install dependencies, run generated code, or access a user's device.
"""
import json

from nova_cloud.task_store import TaskNotFound, _now
from nova_cloud.worker_queue import QueueConflict, _append_task_event, _db, _event, _validate_worker_plan
from nova_cloud.workspace_tools import WorkspaceToolError, execute_workspace_step


def execute_claimed_step(worker_id: str, task_id: str, step_id: int) -> dict:
    if not isinstance(worker_id, str) or not worker_id.strip() or len(worker_id) > 100:
        raise ValueError("Worker identifier must contain 1 to 100 characters.")
    if type(step_id) is not int or not 1 <= step_id <= 12:
        raise ValueError("Step identifier must be an integer from 1 to 12.")

    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """SELECT e.*, t.goal, t.owner_sub FROM task_execution e
            JOIN tasks t ON t.id = e.task_id WHERE e.task_id = ?""",
            (task_id,),
        ).fetchone()
        if row is None:
            raise TaskNotFound("Task was not found.")
        if row["state"] != "leased" or row["lease_owner"] != worker_id:
            raise QueueConflict("Worker does not own an active, non-cancelled task lease.")
        if row["lease_expires_at"] is None or row["lease_expires_at"] < _now():
            raise QueueConflict("Task lease expired; claim it again before executing a step.")
        plan = json.loads(row["plan_json"])
        normalized = _validate_worker_plan(plan, row["goal"])
        if normalized != plan:
            raise QueueConflict("Stored plan failed its execution-time policy revalidation.")
        selected = next((item for item in plan["steps"] if item["id"] == step_id), None)
        if selected is None:
            raise ValueError("Step does not exist in the approved plan.")
        owner_sub = row["owner_sub"]

    # The stable key makes a retry after a lost response return the same project,
    # rather than creating another copy. The project and operation receipt are
    # committed together in the workspace database.
    result = execute_workspace_step(
        owner_sub,
        {"tool": selected["tool"], "arguments": selected["arguments"]},
        idempotency_key=f"nova-task:{task_id}:step:{step_id}",
    )

    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute(
            "SELECT state, lease_owner, lease_expires_at, events_json FROM task_execution WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        if current is None or current["lease_owner"] != worker_id:
            raise QueueConflict("Worker lease changed while the step was executing.")
        if current["state"] not in {"leased", "cancel_requested"}:
            raise QueueConflict("Task is no longer active.")
        if current["lease_expires_at"] is None or current["lease_expires_at"] < _now():
            raise QueueConflict("Task lease expired while the workspace step was running.")
        cancellation_requested = current["state"] == "cancel_requested"
        if not cancellation_requested:
            delivery = {
                "kind": "project",
                "project_id": result["project_id"],
                "project_name": result["project_name"],
            }
            encoded_delivery = json.dumps(delivery, sort_keys=True, separators=(",", ":"))
            task_row = db.execute(
                "SELECT owner_sub, status, delivery_json FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
            if task_row is None or task_row["owner_sub"] != owner_sub or task_row["status"] != "running":
                raise QueueConflict("Task ownership or status changed before delivery could be attached.")
            if task_row["delivery_json"] and task_row["delivery_json"] != encoded_delivery:
                raise QueueConflict("Task already has a different project delivery attached.")
            db.execute(
                "UPDATE tasks SET delivery_json = ?, updated_at = ? WHERE id = ? AND owner_sub = ?",
                (encoded_delivery, _now(), task_id, owner_sub),
            )
        if not result.get("idempotent_replay"):
            message = f"Step {step_id} completed: {result['project_name']} ({result['file_count']} files)."
            events = _event(json.loads(current["events_json"]), "step_completed", message)
            db.execute(
                "UPDATE task_execution SET events_json = ?, updated_at = ? WHERE task_id = ?",
                (events, _now(), task_id),
            )
            _append_task_event(db, task_id, "step_completed", message)
    return {
        "task_id": task_id,
        "step_id": step_id,
        "state": "step_completed",
        "result": result,
        "cancellation_requested": cancellation_requested,
        "instruction": "Stop at the next safe checkpoint and acknowledge cancellation." if cancellation_requested else None,
    }
