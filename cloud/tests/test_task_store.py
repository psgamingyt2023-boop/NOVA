import pytest

from nova_cloud.task_store import (
    TaskConflict, TaskNotFound, cancel_task, create_task, get_task, list_tasks,
)


def test_task_is_persisted_with_explicit_non_execution_state(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_TASK_DB_PATH", str(tmp_path / "private" / "tasks.sqlite3"))
    task = create_task("user-one", "Build a simple notes app.")
    assert task["status"] == "received"
    assert task["progress"] == 0
    assert task["execution_enabled"] is False
    assert "No worker has started" in task["notice"]
    assert get_task("user-one", task["id"])["goal"] == "Build a simple notes app."


def test_task_history_is_scoped_to_owner(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_TASK_DB_PATH", str(tmp_path / "tasks.sqlite3"))
    task = create_task("user-one", "Research a topic.")
    assert len(list_tasks("user-one")) == 1
    assert list_tasks("user-two") == []
    with pytest.raises(TaskNotFound):
        get_task("user-two", task["id"])


def test_task_can_be_cancelled_before_execution(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_TASK_DB_PATH", str(tmp_path / "tasks.sqlite3"))
    task = create_task("user-one", "Prepare a presentation.")
    cancelled = cancel_task("user-one", task["id"])
    assert cancelled["status"] == "cancelled"
    assert cancelled["events"][-1]["type"] == "cancelled"


def test_cancelled_task_cannot_be_cancelled_again(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_TASK_DB_PATH", str(tmp_path / "tasks.sqlite3"))
    task = create_task("user-one", "Prepare a presentation.")
    cancel_task("user-one", task["id"])
    with pytest.raises(TaskConflict):
        cancel_task("user-one", task["id"])


def test_task_goal_is_bounded():
    with pytest.raises(ValueError):
        create_task("user-one", "x" * 4001)



def test_task_event_history_is_bounded(monkeypatch, tmp_path):
    import json
    import sqlite3

    from nova_cloud.task_store import MAX_TASK_EVENTS

    database = tmp_path / "tasks.sqlite3"
    monkeypatch.setenv("NOVA_TASK_DB_PATH", str(database))
    task = create_task("user-one", "Prepare a presentation.")
    events = [
        {"at": f"2026-01-01T00:00:{index % 60:02d}+00:00", "type": "progress", "message": str(index)}
        for index in range(MAX_TASK_EVENTS + 40)
    ]
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE tasks SET events_json = ? WHERE id = ?",
            (json.dumps(events), task["id"]),
        )

    cancelled = cancel_task("user-one", task["id"])
    assert len(cancelled["events"]) == MAX_TASK_EVENTS
    assert cancelled["events"][-1]["type"] == "cancelled"


def test_task_delivery_is_available_until_acknowledged(monkeypatch, tmp_path):
    import uuid
    from nova_cloud.task_store import (
        acknowledge_task_delivery, attach_task_delivery, list_pending_deliveries,
    )
    monkeypatch.setenv("NOVA_TASK_DB_PATH", str(tmp_path / "tasks.sqlite3"))
    task = create_task("user-one", "Build a notes app.")
    from nova_cloud.task_store import _database, _initialize
    with _database() as connection:
        _initialize(connection)
        connection.execute("UPDATE tasks SET status = 'running' WHERE id = ?", (task["id"],))
    delivery = {
        "kind": "project",
        "project_id": str(uuid.uuid4()),
        "project_name": "notes-app",
    }
    attach_task_delivery("user-one", task["id"], delivery)
    assert list_pending_deliveries("user-one") == []
    with _database() as connection:
        connection.execute("UPDATE tasks SET status = 'completed' WHERE id = ?", (task["id"],))
    pending = list_pending_deliveries("user-one")
    assert len(pending) == 1
    assert pending[0]["task_id"] == task["id"]
    assert pending[0]["project_id"] == delivery["project_id"]
    assert list_pending_deliveries("user-two") == []
    assert acknowledge_task_delivery("user-one", task["id"])["acknowledged"] is True
    assert list_pending_deliveries("user-one") == []
    assert acknowledge_task_delivery("user-one", task["id"])["acknowledged"] is True


def test_task_delivery_rejects_invalid_or_conflicting_metadata(monkeypatch, tmp_path):
    import uuid
    from nova_cloud.task_store import TaskConflict, attach_task_delivery
    monkeypatch.setenv("NOVA_TASK_DB_PATH", str(tmp_path / "tasks.sqlite3"))
    task = create_task("user-one", "Build a notes app.")
    from nova_cloud.task_store import _database, _initialize
    with _database() as connection:
        _initialize(connection)
        connection.execute("UPDATE tasks SET status = 'running' WHERE id = ?", (task["id"],))
    with pytest.raises(ValueError):
        attach_task_delivery("user-one", task["id"], {
            "kind": "project", "project_id": "not-a-uuid", "project_name": "../outside",
        })
    first = {"kind": "project", "project_id": str(uuid.uuid4()), "project_name": "notes"}
    attach_task_delivery("user-one", task["id"], first)
    with pytest.raises(TaskConflict):
        attach_task_delivery("user-one", task["id"], {
            "kind": "project", "project_id": str(uuid.uuid4()), "project_name": "other",
        })
