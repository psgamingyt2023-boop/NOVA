"""Durable, user-scoped NOVA task records.

This is the control-plane task ledger, not a worker. It records user intent,
status transitions and progress without executing task instructions. A future
worker must claim tasks through a separate trusted service and enforce policy.
"""
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import re


class TaskStoreNotConfigured(RuntimeError):
    pass


class TaskNotFound(LookupError):
    pass


class TaskConflict(RuntimeError):
    pass


MAX_TASKS_PER_USER = 100
MAX_TASK_EVENTS = 250


def _database_path() -> Path:
    configured = os.getenv("NOVA_TASK_DB_PATH", "").strip()
    if not configured:
        raise TaskStoreNotConfigured("Private task storage is not configured.")
    path = Path(configured).expanduser()
    if not path.is_absolute():
        raise TaskStoreNotConfigured("Task database path must be absolute.")
    return path


@contextmanager
def _database():
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    try:
        os.chmod(path, 0o600)
    except OSError:
        connection.close()
        raise
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _initialize(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            owner_sub TEXT NOT NULL,
            goal TEXT NOT NULL,
            status TEXT NOT NULL,
            progress INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            events_json TEXT NOT NULL,
            delivery_json TEXT,
            delivery_ack_at TEXT
        )
    """)
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(tasks)")}
    if "delivery_json" not in columns:
        connection.execute("ALTER TABLE tasks ADD COLUMN delivery_json TEXT")
    if "delivery_ack_at" not in columns:
        connection.execute("ALTER TABLE tasks ADD COLUMN delivery_ack_at TEXT")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_tasks_owner_updated ON tasks(owner_sub, updated_at DESC)"
    )


def _record(row: sqlite3.Row) -> dict:
    status = row["status"]
    notices = {
        "received": "Task request saved. No worker has started.",
        "awaiting_approval": "A plan is ready for review. No worker has started.",
        "queued": "The reviewed plan is approved and queued. No worker has claimed it.",
        "running": "A worker lease is active. Queue status does not prove that code or tools have executed.",
        "cancel_requested": "Cancellation requested. The worker must stop at its next safe checkpoint.",
        "completed": "A worker reported completion. Verify delivered files and test results independently.",
        "cancelled": "The task was cancelled before completion.",
        "failed": "The task stopped after its worker lease retry limit.",
        "paused": "The task is paused.",
    }
    return {
        "id": row["id"],
        "goal": row["goal"],
        "status": status,
        "progress": row["progress"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "events": json.loads(row["events_json"]),
        "worker_claimed": status in {"running", "cancel_requested"},
        "execution_enabled": False,
        "notice": notices.get(status, "Task status is not recognized."),
        "delivery": json.loads(row["delivery_json"]) if row["delivery_json"] else None,
        "delivery_acknowledged": bool(row["delivery_ack_at"]),
    }


def create_task(owner_sub: str, goal: str) -> dict:
    if not isinstance(owner_sub, str) or not owner_sub or len(owner_sub) > 256:
        raise ValueError("Authenticated user identifier is invalid.")
    if not isinstance(goal, str) or not goal.strip() or len(goal) > 4000:
        raise ValueError("Task goal must contain 1 to 4,000 characters.")
    goal = goal.strip()
    task_id = str(uuid.uuid4())
    now = _now()
    events = [{
        "at": now,
        "type": "received",
        "message": "NOVA saved this task request. It is waiting for a configured worker.",
    }]
    with _database() as connection:
        _initialize(connection)
        count = connection.execute(
            "SELECT COUNT(*) AS count FROM tasks WHERE owner_sub = ?",
            (owner_sub,),
        ).fetchone()["count"]
        if count >= MAX_TASKS_PER_USER:
            raise TaskConflict("Task history limit reached for this account.")
        connection.execute(
            """INSERT INTO tasks
            (id, owner_sub, goal, status, progress, created_at, updated_at, events_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (task_id, owner_sub, goal, "received", 0, now, now,
             json.dumps(events, ensure_ascii=False)),
        )
        row = connection.execute(
            "SELECT * FROM tasks WHERE id = ? AND owner_sub = ?",
            (task_id, owner_sub),
        ).fetchone()
    return _record(row)


def list_tasks(owner_sub: str, limit: int = 50) -> list[dict]:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Task list limit must be between 1 and 100.")
    with _database() as connection:
        _initialize(connection)
        rows = connection.execute(
            "SELECT * FROM tasks WHERE owner_sub = ? ORDER BY updated_at DESC LIMIT ?",
            (owner_sub, limit),
        ).fetchall()
    return [_record(row) for row in rows]


def get_task(owner_sub: str, task_id: str) -> dict:
    with _database() as connection:
        _initialize(connection)
        row = connection.execute(
            "SELECT * FROM tasks WHERE id = ? AND owner_sub = ?",
            (task_id, owner_sub),
        ).fetchone()
    if row is None:
        raise TaskNotFound("Task was not found.")
    return _record(row)


def attach_task_delivery(owner_sub: str, task_id: str, delivery: dict) -> dict:
    """Attach a bounded project-delivery reference to its owning task."""
    if not isinstance(delivery, dict) or set(delivery) != {"kind", "project_id", "project_name"}:
        raise ValueError("Task delivery has an invalid structure.")
    if delivery["kind"] != "project":
        raise ValueError("Only project deliveries are supported.")
    project_id = delivery["project_id"]
    project_name = delivery["project_name"]
    try:
        uuid.UUID(project_id)
    except (TypeError, ValueError, AttributeError) as error:
        raise ValueError("Project delivery identifier is invalid.") from error
    if not isinstance(project_name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", project_name):
        raise ValueError("Project delivery name is invalid.")
    encoded = json.dumps(
        {"kind": "project", "project_id": project_id, "project_name": project_name},
        sort_keys=True, separators=(",", ":"),
    )
    with _database() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT status, delivery_json FROM tasks WHERE id = ? AND owner_sub = ?",
            (task_id, owner_sub),
        ).fetchone()
        if row is None:
            raise TaskNotFound("Task was not found.")
        if row["status"] not in {"running", "cancel_requested"}:
            raise TaskConflict("A delivery can only be attached while its task is active.")
        if row["delivery_json"] and row["delivery_json"] != encoded:
            raise TaskConflict("This task already has a different delivery attached.")
        connection.execute(
            "UPDATE tasks SET delivery_json = ?, updated_at = ? WHERE id = ? AND owner_sub = ?",
            (encoded, _now(), task_id, owner_sub),
        )
    return {"task_id": task_id, "delivery": json.loads(encoded)}


def list_pending_deliveries(owner_sub: str, limit: int = 10) -> list[dict]:
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Delivery list limit must be between 1 and 50.")
    with _database() as connection:
        _initialize(connection)
        rows = connection.execute(
            """SELECT id, goal, updated_at, delivery_json FROM tasks
            WHERE owner_sub = ? AND status = 'completed'
            AND delivery_json IS NOT NULL AND delivery_ack_at IS NULL
            ORDER BY updated_at DESC LIMIT ?""",
            (owner_sub, limit),
        ).fetchall()
    return [{
        "task_id": row["id"],
        "goal": row["goal"],
        "completed_at": row["updated_at"],
        **json.loads(row["delivery_json"]),
    } for row in rows]


def acknowledge_task_delivery(owner_sub: str, task_id: str) -> dict:
    now = _now()
    with _database() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """SELECT status, delivery_json, delivery_ack_at FROM tasks
            WHERE id = ? AND owner_sub = ?""",
            (task_id, owner_sub),
        ).fetchone()
        if row is None:
            raise TaskNotFound("Task was not found.")
        if row["status"] != "completed" or not row["delivery_json"]:
            raise TaskConflict("This task has no completed project delivery.")
        if row["delivery_ack_at"] is None:
            connection.execute(
                "UPDATE tasks SET delivery_ack_at = ?, updated_at = ? WHERE id = ? AND owner_sub = ?",
                (now, now, task_id, owner_sub),
            )
            events = json.loads(connection.execute(
                "SELECT events_json FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()["events_json"])
            events.append({
                "at": now,
                "type": "delivery_acknowledged",
                "message": "The completed project was acknowledged on a signed-in NOVA desktop.",
            })
            connection.execute(
                "UPDATE tasks SET events_json = ? WHERE id = ?",
                (json.dumps(events[-MAX_TASK_EVENTS:], ensure_ascii=False), task_id),
            )
    return {"task_id": task_id, "acknowledged": True}


def cancel_task(owner_sub: str, task_id: str) -> dict:
    now = _now()
    with _database() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT * FROM tasks WHERE id = ? AND owner_sub = ?",
            (task_id, owner_sub),
        ).fetchone()
        if row is None:
            raise TaskNotFound("Task was not found.")
        current = row["status"]
        if current not in {"received", "awaiting_approval", "queued", "paused", "running"}:
            raise TaskConflict("This task can no longer be cancelled from its current state.")
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'task_execution'"
        ).fetchone()
        execution = None
        if table:
            execution = connection.execute(
                "SELECT state FROM task_execution WHERE task_id = ? AND owner_sub = ?",
                (task_id, owner_sub),
            ).fetchone()

        if current == "running" and execution and execution["state"] == "leased":
            new_status = "cancel_requested"
            message = "Cancellation requested; the active worker must stop at its next safe checkpoint."
            connection.execute(
                """UPDATE task_execution SET state = 'cancel_requested', updated_at = ?
                WHERE task_id = ? AND owner_sub = ? AND state = 'leased'""",
                (now, task_id, owner_sub),
            )
        else:
            new_status = "cancelled"
            message = "The task was cancelled before a worker claimed it."
            if execution and execution["state"] in {"queued", "awaiting_approval"}:
                connection.execute(
                    """UPDATE task_execution SET state = 'cancelled', updated_at = ?
                    WHERE task_id = ? AND owner_sub = ? AND state IN ('queued', 'awaiting_approval')""",
                    (now, task_id, owner_sub),
                )

        events = json.loads(row["events_json"])
        event_type = "cancellation_requested" if new_status == "cancel_requested" else "cancelled"
        events.append({"at": now, "type": event_type, "message": message})
        events = events[-MAX_TASK_EVENTS:]
        connection.execute(
            "UPDATE tasks SET status = ?, updated_at = ?, events_json = ? WHERE id = ? AND owner_sub = ?",
            (new_status, now, json.dumps(events, ensure_ascii=False), task_id, owner_sub),
        )
        updated = connection.execute(
            "SELECT * FROM tasks WHERE id = ? AND owner_sub = ?",
            (task_id, owner_sub),
        ).fetchone()
    return _record(updated)
