"""Approval-gated execution queue primitives for NOVA Cloud.

This module stores only validated, reviewed cloud-workspace plans. It does not
execute code or invoke tools. A future isolated worker must enforce the same
capability policy inside its sandbox.
"""
import hashlib
import json
import os
import sqlite3
import hmac
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nova_cloud.task_store import TaskNotFound, _database_path, _now, _initialize
from nova_cloud.orchestrator import ARGUMENT_SCHEMAS, TOOL_POLICY, _validate_arguments


class QueueNotConfigured(RuntimeError):
    pass


class QueueConflict(RuntimeError):
    pass


MAX_LEASE_SECONDS = 300
MAX_ATTEMPTS = 3
MAX_TASK_EVENTS = 250
ALLOWED_WORKER_TOOLS = {
    "research", "create_presentation", "create_document",
    "create_spreadsheet", "create_code_project", "run_project_tests",
    "package_project",
}


@contextmanager
def _db():
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA foreign_keys = ON")
        _initialize(connection)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS task_execution (
                task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
                owner_sub TEXT NOT NULL,
                plan_json TEXT NOT NULL,
                plan_hash TEXT NOT NULL,
                state TEXT NOT NULL,
                approved_at TEXT,
                lease_owner TEXT,
                lease_expires_at TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,
                progress INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                events_json TEXT NOT NULL
            )
        """)
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()



def _append_task_event(db: sqlite3.Connection, task_id: str, kind: str, message: str, at: str | None = None) -> None:
    timestamp = at or _now()
    row = db.execute("SELECT events_json FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        return
    events = json.loads(row["events_json"])
    events.append({"at": timestamp, "type": kind, "message": message[:300]})
    events = events[-MAX_TASK_EVENTS:]
    db.execute(
        "UPDATE tasks SET events_json = ?, updated_at = ? WHERE id = ?",
        (json.dumps(events, ensure_ascii=False), timestamp, task_id),
    )


def _event(events: list, kind: str, message: str) -> str:
    events.append({"at": _now(), "type": kind, "message": message[:300]})
    return json.dumps(events[-MAX_TASK_EVENTS:], ensure_ascii=False)


def _validate_worker_plan(plan: dict, goal: str) -> dict:
    """Revalidate the complete plan at the queue trust boundary.

    Never rely only on the planner having validated a payload: this function is
    also called by the approval API and must reject forged or stale structures.
    """
    required_plan_keys = {"goal", "summary", "steps", "execution_enabled", "notice"}
    if not isinstance(plan, dict) or set(plan) != required_plan_keys:
        raise ValueError("The reviewed plan has an invalid structure.")
    if plan.get("goal") != goal:
        raise ValueError("The reviewed plan must match the saved task goal.")
    if plan.get("execution_enabled") is not False:
        raise ValueError("Plans must remain disabled until the user approves them.")
    summary = plan.get("summary")
    notice = plan.get("notice")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 800:
        raise ValueError("The reviewed plan needs a concise summary.")
    if not isinstance(notice, str) or not notice.strip() or len(notice) > 500:
        raise ValueError("The reviewed plan notice is invalid.")
    steps = plan.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= 12:
        raise ValueError("The plan must contain between 1 and 12 steps.")

    required_step_keys = {
        "id", "tool", "description", "arguments", "execution_zone",
        "approval_required", "status",
    }
    normalized_steps = []
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict) or set(step) != required_step_keys:
            raise ValueError(f"Task step {index} has an invalid structure.")
        tool = step.get("tool")
        if not isinstance(tool, str) or tool not in ALLOWED_WORKER_TOOLS:
            raise ValueError("Only cloud-workspace capabilities can enter the worker queue.")
        if type(step.get("id")) is not int or step["id"] != index:
            raise ValueError("Task step identifiers must be sequential integers.")
        description = step.get("description")
        if (
            not isinstance(description, str) or not description.strip()
            or len(description) > 500
            or any(ord(char) < 32 for char in description)
        ):
            raise ValueError(f"Task step {index} needs a short, single-line description.")
        policy = TOOL_POLICY.get(tool)
        if (
            policy is None
            or policy["zone"] != "cloud_workspace"
            or step.get("execution_zone") != policy["zone"]
            or step.get("approval_required") is not policy["approval"]
        ):
            raise ValueError("The worker queue cannot run local-device or external-account actions.")
        if step.get("status") != "proposed":
            raise ValueError("Only unexecuted proposed steps can be approved.")
        # Reuse the planner's closed schema validator so the queue cannot be
        # tricked into accepting shell/script keys or malformed tool arguments.
        arguments = _validate_arguments(tool, step.get("arguments"), index)
        normalized_steps.append({
            "id": index,
            "tool": tool,
            "description": " ".join(description.split()),
            "arguments": arguments,
            "execution_zone": "cloud_workspace",
            "approval_required": False,
            "status": "proposed",
        })
    return {
        "goal": goal,
        "summary": summary.strip(),
        "steps": normalized_steps,
        "execution_enabled": False,
        "notice": notice.strip(),
    }


def save_reviewed_plan(owner_sub: str, task_id: str, plan: dict) -> dict:
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        task = db.execute(
            "SELECT goal, status FROM tasks WHERE id = ? AND owner_sub = ?",
            (task_id, owner_sub),
        ).fetchone()
        if task is None:
            raise TaskNotFound("Task was not found.")
        if task["status"] != "received":
            raise QueueConflict("A plan can only be attached to a newly received task.")
        normalized = _validate_worker_plan(plan, task["goal"])
        encoded = json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        now = _now()
        events = _event([], "plan_ready", "A bounded cloud-workspace plan is ready for your review.")
        db.execute("""
            INSERT INTO task_execution
            (task_id, owner_sub, plan_json, plan_hash, state, updated_at, events_json)
            VALUES (?, ?, ?, ?, 'awaiting_approval', ?, ?)
        """, (task_id, owner_sub, encoded, digest, now, events))
        db.execute(
            "UPDATE tasks SET status = 'awaiting_approval', updated_at = ? WHERE id = ? AND owner_sub = ?",
            (now, task_id, owner_sub),
        )
        _append_task_event(db, task_id, "plan_ready", "A cloud-workspace plan is ready for your review.", now)
    return {"task_id": task_id, "state": "awaiting_approval", "plan": normalized, "plan_hash": digest}


def approve_reviewed_plan(owner_sub: str, task_id: str, plan_hash: str) -> dict:
    if not isinstance(plan_hash, str) or len(plan_hash) != 64:
        raise ValueError("A valid reviewed plan hash is required.")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT * FROM task_execution WHERE task_id = ? AND owner_sub = ?",
            (task_id, owner_sub),
        ).fetchone()
        if row is None:
            raise TaskNotFound("Task was not found.")
        if row["state"] != "awaiting_approval":
            raise QueueConflict("This plan is not waiting for approval.")
        if not hmac.compare_digest(row["plan_hash"], plan_hash):
            raise QueueConflict("The plan changed. Review the latest plan before approving it.")
        now = _now()
        events = json.loads(row["events_json"])
        events_json = _event(events, "approved", "You approved this exact plan for cloud-workspace execution.")
        db.execute("""
            UPDATE task_execution SET state = 'queued', approved_at = ?, updated_at = ?, events_json = ?
            WHERE task_id = ? AND owner_sub = ?
        """, (now, now, events_json, task_id, owner_sub))
        db.execute(
            "UPDATE tasks SET status = 'queued', updated_at = ? WHERE id = ? AND owner_sub = ?",
            (now, task_id, owner_sub),
        )
        _append_task_event(db, task_id, "approved", "You approved this exact plan for cloud-workspace execution.", now)
    return {"task_id": task_id, "state": "queued", "approved_at": now}


def claim_next_task(worker_id: str, lease_seconds: int = 90) -> dict | None:
    if not isinstance(worker_id, str) or not worker_id.strip() or len(worker_id) > 100:
        raise ValueError("Worker identifier must contain 1 to 100 characters.")
    if type(lease_seconds) is not int or not 15 <= lease_seconds <= MAX_LEASE_SECONDS:
        raise ValueError(f"Lease duration must be between 15 and {MAX_LEASE_SECONDS} seconds.")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        # Expired leases are retried only a bounded number of times.
        expired = db.execute("""
            SELECT task_id, owner_sub, attempts, events_json, state FROM task_execution
            WHERE state IN ('leased', 'cancel_requested') AND lease_expires_at < ?
        """, (now,)).fetchall()
        for item in expired:
            events = json.loads(item["events_json"])
            if item["state"] == "cancel_requested":
                state = "cancelled"
                task_state = "cancelled"
                kind = "cancelled"
                message = "Cancellation acknowledged by lease expiry; the task will not be retried."
            elif item["attempts"] >= MAX_ATTEMPTS:
                state = "failed"
                task_state = "failed"
                kind = "lease_exhausted"
                message = "Worker lease expired too many times; task stopped safely."
            else:
                state = "queued"
                task_state = "queued"
                kind = "lease_expired"
                message = "Worker lease expired; task returned to the queue."
            db.execute("""
                UPDATE task_execution SET state = ?, lease_owner = NULL, lease_expires_at = NULL,
                updated_at = ?, events_json = ? WHERE task_id = ?
            """, (state, now, _event(events, kind, message), item["task_id"]))
            db.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                (task_state, now, item["task_id"]),
            )
            _append_task_event(db, item["task_id"], kind, message, now)
        row = db.execute("""
            SELECT e.*, t.goal FROM task_execution e
            JOIN tasks t ON t.id = e.task_id
            WHERE e.state = 'queued' AND e.attempts < ?
            ORDER BY e.updated_at ASC LIMIT 1
        """, (MAX_ATTEMPTS,)).fetchone()
        if row is None:
            return None
        expires = (now_dt + timedelta(seconds=lease_seconds)).isoformat()
        events = json.loads(row["events_json"])
        db.execute("""
            UPDATE task_execution SET state = 'leased', lease_owner = ?, lease_expires_at = ?,
            attempts = attempts + 1, updated_at = ?, events_json = ?
            WHERE task_id = ? AND state = 'queued'
        """, (worker_id.strip(), expires, now, _event(events, "claimed", "A trusted worker claimed this approved task."), row["task_id"]))
        db.execute(
            "UPDATE tasks SET status = 'running', updated_at = ? WHERE id = ?",
            (now, row["task_id"]),
        )
        _append_task_event(db, row["task_id"], "claimed", "A trusted worker claimed this approved task.", now)
        return {
            "task_id": row["task_id"],
            "goal": row["goal"],
            "plan": json.loads(row["plan_json"]),
            "attempt": row["attempts"] + 1,
            "lease_expires_at": expires,
            "notice": "Lease granted for a reviewed cloud-workspace plan only. This API does not execute the plan.",
        }


def heartbeat_task(worker_id: str, task_id: str, progress: int, message: str, lease_seconds: int = 90) -> dict:
    if not isinstance(message, str) or not message.strip() or len(message) > 300:
        raise ValueError("A short progress message is required.")
    if type(progress) is not int or not 0 <= progress <= 99:
        raise ValueError("Progress must be an integer from 0 to 99; completion uses the finish endpoint.")
    if type(lease_seconds) is not int or not 15 <= lease_seconds <= MAX_LEASE_SECONDS:
        raise ValueError(f"Lease duration must be between 15 and {MAX_LEASE_SECONDS} seconds.")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT * FROM task_execution WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        if row is None:
            raise TaskNotFound("Task was not found.")
        if row["state"] not in {"leased", "cancel_requested"} or row["lease_owner"] != worker_id:
            raise QueueConflict("Worker does not own the active task lease.")
        if row["lease_expires_at"] < _now():
            raise QueueConflict("Task lease expired; claim it again before reporting progress.")
        if progress < db.execute("SELECT progress FROM tasks WHERE id = ?", (task_id,)).fetchone()["progress"]:
            raise ValueError("Progress cannot move backwards.")
        now_dt = datetime.now(timezone.utc)
        expires = (now_dt + timedelta(seconds=lease_seconds)).isoformat()
        events = json.loads(row["events_json"])
        cancellation_requested = row["state"] == "cancel_requested"
        if cancellation_requested:
            expires = row["lease_expires_at"]
            db.execute("""
                UPDATE task_execution SET updated_at = ?, events_json = ?
                WHERE task_id = ?
            """, (now_dt.isoformat(), _event(events, "progress", message), task_id))
        else:
            db.execute("""
                UPDATE task_execution SET lease_expires_at = ?, updated_at = ?, events_json = ?
                WHERE task_id = ?
            """, (expires, now_dt.isoformat(), _event(events, "progress", message), task_id))
        db.execute(
            "UPDATE tasks SET progress = ?, updated_at = ? WHERE id = ?",
            (progress, now_dt.isoformat(), task_id),
        )
        _append_task_event(db, task_id, "progress", message, now_dt.isoformat())
    return {
        "task_id": task_id,
        "progress": progress,
        "lease_expires_at": expires,
        "cancellation_requested": cancellation_requested,
        "instruction": "Stop at the next safe checkpoint and acknowledge cancellation." if cancellation_requested else None,
    }


def finish_task(worker_id: str, task_id: str, result_summary: str) -> dict:
    if not isinstance(result_summary, str) or not result_summary.strip() or len(result_summary) > 1000:
        raise ValueError("A result summary of at most 1,000 characters is required.")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM task_execution WHERE task_id = ?", (task_id,)).fetchone()
        if row is None:
            raise TaskNotFound("Task was not found.")
        if row["state"] != "leased" or row["lease_owner"] != worker_id:
            raise QueueConflict("Worker does not own an active, non-cancelled task lease.")
        if row["lease_expires_at"] < _now():
            raise QueueConflict("Task lease expired; it cannot be marked complete.")
        now = _now()
        events = json.loads(row["events_json"])
        db.execute("""
            UPDATE task_execution SET state = 'completed', lease_owner = NULL,
            lease_expires_at = NULL, updated_at = ?, events_json = ?
            WHERE task_id = ?
        """, (now, _event(events, "completed", result_summary), task_id))
        db.execute(
            "UPDATE tasks SET status = 'completed', progress = 100, updated_at = ? WHERE id = ?",
            (now, task_id),
        )
        _append_task_event(db, task_id, "completed", result_summary, now)
    return {"task_id": task_id, "state": "completed", "progress": 100, "result_summary": result_summary}


def acknowledge_cancellation(worker_id: str, task_id: str, message: str = "Worker stopped at a safe checkpoint.") -> dict:
    if not isinstance(message, str) or not message.strip() or len(message) > 300:
        raise ValueError("A short cancellation acknowledgement is required.")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM task_execution WHERE task_id = ?", (task_id,)).fetchone()
        if row is None:
            raise TaskNotFound("Task was not found.")
        if row["state"] != "cancel_requested" or row["lease_owner"] != worker_id:
            raise QueueConflict("Worker does not own a task with a pending cancellation request.")
        now = _now()
        events = json.loads(row["events_json"])
        db.execute("""
            UPDATE task_execution SET state = 'cancelled', lease_owner = NULL,
            lease_expires_at = NULL, updated_at = ?, events_json = ?
            WHERE task_id = ? AND state = 'cancel_requested' AND lease_owner = ?
        """, (now, _event(events, "cancelled", message), task_id, worker_id))
        db.execute("UPDATE tasks SET status = 'cancelled', updated_at = ? WHERE id = ?", (now, task_id))
        _append_task_event(db, task_id, "cancelled", message, now)
    return {"task_id": task_id, "state": "cancelled", "acknowledged": True}
