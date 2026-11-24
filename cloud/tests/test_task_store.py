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
