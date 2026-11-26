import time

import pytest

from nova_cloud import worker_service


def _task():
    return {
        "task_id": "12345678-1234-4234-8234-123456789abc",
        "attempt": 1,
        "progress": 0,
        "plan": {"steps": [{"id": 1, "tool": "create_code_project"}]},
    }


def test_run_once_returns_false_when_queue_is_idle(monkeypatch):
    monkeypatch.setattr(worker_service, "claim_next_task", lambda *_args, **_kwargs: None)
    assert worker_service.run_once("worker-a") is False


def test_process_task_runs_only_claimed_steps_and_finishes(monkeypatch):
    monkeypatch.setattr(worker_service, "LEASE_RENEW_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(worker_service, "heartbeat_task", lambda *args, **kwargs: {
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


def test_long_step_renews_lease_until_handler_returns(monkeypatch):
    renewals = []
    monkeypatch.setattr(worker_service, "LEASE_RENEW_INTERVAL_SECONDS", 0.01)

    def heartbeat(worker, task_id, progress, message, **kwargs):
        renewals.append((progress, kwargs.get("lease_seconds")))
        return {"cancellation_requested": False}

    def slow_step(*_args):
        time.sleep(0.055)
        return {"cancellation_requested": False, "result": {"project_name": "slow-app"}}

    monkeypatch.setattr(worker_service, "heartbeat_task", heartbeat)
    monkeypatch.setattr(worker_service, "execute_claimed_step", slow_step)
    result = worker_service._execute_with_lease_renewal("worker-a", _task(), {"id": 1})
    assert result["result"]["project_name"] == "slow-app"
    assert len(renewals) >= 2
    assert all(duration == worker_service.LEASE_SECONDS for _, duration in renewals)


def test_lease_renewal_observes_cancellation(monkeypatch):
    monkeypatch.setattr(worker_service, "LEASE_RENEW_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(worker_service, "heartbeat_task", lambda *args, **kwargs: {
        "cancellation_requested": True,
    })

    def slow_step(*_args):
        time.sleep(0.03)
        return {"cancellation_requested": False, "result": {"project_name": "slow-app"}}

    monkeypatch.setattr(worker_service, "execute_claimed_step", slow_step)
    result = worker_service._execute_with_lease_renewal("worker-a", _task(), {"id": 1})
    assert result["cancellation_requested"] is True


def test_lease_renewal_failure_prevents_false_completion(monkeypatch):
    monkeypatch.setattr(worker_service, "LEASE_RENEW_INTERVAL_SECONDS", 0.01)

    def fail_heartbeat(*_args, **_kwargs):
        raise RuntimeError("lease store unavailable")

    monkeypatch.setattr(worker_service, "heartbeat_task", fail_heartbeat)
    monkeypatch.setattr(worker_service, "execute_claimed_step", lambda *_args: {
        "cancellation_requested": False,
        "result": {"project_name": "slow-app"},
    })
    # The handler may finish quickly, before the renewal thread runs. Force it
    # to stay active long enough to exercise the failing renewal path.
    def slow_step(*_args):
        time.sleep(0.03)
        return {"cancellation_requested": False, "result": {"project_name": "slow-app"}}

    monkeypatch.setattr(worker_service, "execute_claimed_step", slow_step)
    with pytest.raises(worker_service.QueueConflict, match="could not be renewed"):
        worker_service._execute_with_lease_renewal("worker-a", _task(), {"id": 1})


def test_process_task_acknowledges_cancellation_before_execution(monkeypatch):
    executed = []
    monkeypatch.setattr(worker_service, "heartbeat_task", lambda *args, **kwargs: {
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
    monkeypatch.setattr(worker_service, "LEASE_RENEW_INTERVAL_SECONDS", 1)
    heartbeats = iter([
        {"cancellation_requested": False},
        {"cancellation_requested": True},
    ])
    monkeypatch.setattr(worker_service, "heartbeat_task", lambda *args, **kwargs: next(heartbeats))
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
    monkeypatch.setattr(worker_service, "LEASE_RENEW_INTERVAL_SECONDS", 1)
    monkeypatch.setattr(worker_service, "heartbeat_task", lambda worker, task_id, progress, message, **kwargs: (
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



def test_process_task_includes_static_validation_in_completion_summary(monkeypatch):
    monkeypatch.setattr(worker_service, "LEASE_RENEW_INTERVAL_SECONDS", 1)
    monkeypatch.setattr(worker_service, "heartbeat_task", lambda *args, **kwargs: {
        "cancellation_requested": False,
    })
    monkeypatch.setattr(worker_service, "execute_claimed_step", lambda *args: {
        "cancellation_requested": False,
        "result": {
            "project_name": "validated-app",
            "static_validation": {
                "passed": True,
                "checked_file_count": 4,
                "skipped_file_count": 1,
            },
        },
    })
    monkeypatch.setattr(worker_service, "finish_task", lambda worker, task, summary: {
        "task_id": task, "state": "completed", "result_summary": summary,
    })
    result = worker_service.process_task("worker-a", _task())
    assert "static checks passed: 4 files checked, 1 skipped" in result["result_summary"]
