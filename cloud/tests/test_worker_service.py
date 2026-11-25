import pytest

from nova_cloud import worker_service


def _task():
    return {
        "task_id": "12345678-1234-4234-8234-123456789abc",
        "attempt": 1,
        "plan": {"steps": [{"id": 1, "tool": "create_code_project"}]},
    }


def test_run_once_returns_false_when_queue_is_idle(monkeypatch):
    monkeypatch.setattr(worker_service, "claim_next_task", lambda *_args, **_kwargs: None)
    assert worker_service.run_once("worker-a") is False


def test_process_task_runs_only_claimed_steps_and_finishes(monkeypatch):
    calls = []
    monkeypatch.setattr(worker_service, "heartbeat_task", lambda *args: {
        "cancellation_requested": False,
    })
    monkeypatch.setattr(worker_service, "execute_claimed_step", lambda worker, task, step: {
        "cancellation_requested": False,
        "result": {"project_name": "notes-app"},
    })
    monkeypatch.setattr(worker_service, "finish_task", lambda worker, task, summary: {
        "task_id": task, "state": "completed", "result_summary": summary,
    })
    result = worker_service.process_task("worker-a", _task())
    assert result["state"] == "completed"
    assert "notes-app" in result["result_summary"]


def test_process_task_acknowledges_cancellation_before_execution(monkeypatch):
    executed = []
    acknowledged = []
    monkeypatch.setattr(worker_service, "heartbeat_task", lambda *args: {
        "cancellation_requested": True,
    })
    monkeypatch.setattr(
        worker_service, "execute_claimed_step",
        lambda *args: executed.append(args),
    )
    monkeypatch.setattr(worker_service, "acknowledge_cancellation", lambda *args: {
        "task_id": args[1], "state": "cancelled", "acknowledged": True,
    })
    result = worker_service.process_task("worker-a", _task())
    assert result["state"] == "cancelled"
    assert executed == []


def test_process_task_acknowledges_cancellation_after_step(monkeypatch):
    calls = []
    heartbeats = iter([
        {"cancellation_requested": False},
    ])
    monkeypatch.setattr(worker_service, "heartbeat_task", lambda *args: next(heartbeats))
    monkeypatch.setattr(worker_service, "execute_claimed_step", lambda *args: {
        "cancellation_requested": True,
        "result": {"project_name": "notes-app"},
    })
    monkeypatch.setattr(worker_service, "acknowledge_cancellation", lambda *args: {
        "task_id": args[1], "state": "cancelled", "acknowledged": True,
    })
    monkeypatch.setattr(worker_service, "finish_task", lambda *args: calls.append(args))
    result = worker_service.process_task("worker-a", _task())
    assert result["state"] == "cancelled"
    assert calls == []


def test_run_forever_waits_when_idle_and_stops(monkeypatch):
    class StopAfterWait:
        def __init__(self):
            self.calls = 0
        def is_set(self):
            return self.calls > 0
        def wait(self, seconds):
            assert seconds == 2
            self.calls += 1

    stop = StopAfterWait()
    monkeypatch.setattr(worker_service, "run_once", lambda _worker: False)
    worker_service.run_forever("worker-a", 2, stop)
    assert stop.calls == 1


def test_worker_poll_interval_is_bounded():
    with pytest.raises(ValueError):
        worker_service.run_forever("worker-a", 0)


def test_process_task_never_moves_progress_backwards_on_retry(monkeypatch):
    progress_values = []
    task = _task()
    task["progress"] = 90
    monkeypatch.setattr(worker_service, "heartbeat_task", lambda worker, task_id, progress, message: (
        progress_values.append(progress) or {"cancellation_requested": False}
    ))
    monkeypatch.setattr(worker_service, "execute_claimed_step", lambda *args: {
        "cancellation_requested": False,
        "result": {"project_name": "notes-app"},
    })
    monkeypatch.setattr(worker_service, "finish_task", lambda worker, task_id, summary: {
        "task_id": task_id, "state": "completed", "result_summary": summary,
    })
    result = worker_service.process_task("worker-a", task)
    assert result["state"] == "completed"
    assert progress_values
    assert all(value >= 90 for value in progress_values)
