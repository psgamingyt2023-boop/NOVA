import json

import pytest

from nova_cloud.task_store import TaskNotFound, create_task
from nova_cloud.worker_queue import (
    QueueConflict, approve_reviewed_plan, claim_next_task, finish_task,
    acknowledge_cancellation, heartbeat_task, save_reviewed_plan,
)


def plan_for(goal="Build a tiny notes app."):
    return {
        "goal": goal,
        "summary": "Create and test a small project in the isolated cloud workspace.",
        "steps": [
            {
                "id": 1,
                "tool": "create_code_project",
                "description": "Create the project files.",
                "arguments": {
                    "project_name": "tiny-notes",
                    "language": "python",
                    "description": "A small notes app with a basic test suite.",
                },
                "execution_zone": "cloud_workspace",
                "approval_required": False,
                "status": "proposed",
            }
        ],
        "execution_enabled": False,
        "notice": "Reviewed plan only.",
    }


def setup_task(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_TASK_DB_PATH", str(tmp_path / "private" / "tasks.sqlite3"))
    task = create_task("user-one", "Build a tiny notes app.")
    return task


def test_worker_cannot_claim_unapproved_task(monkeypatch, tmp_path):
    setup_task(monkeypatch, tmp_path)
    assert claim_next_task("worker-a") is None


def test_only_exact_approved_cloud_plan_can_be_claimed(monkeypatch, tmp_path):
    task = setup_task(monkeypatch, tmp_path)
    saved = save_reviewed_plan("user-one", task["id"], plan_for())
    assert saved["state"] == "awaiting_approval"
    with pytest.raises(QueueConflict, match="changed"):
        approve_reviewed_plan("user-one", task["id"], "0" * 64)

    approved = approve_reviewed_plan("user-one", task["id"], saved["plan_hash"])
    assert approved["state"] == "queued"

    claimed = claim_next_task("worker-a", lease_seconds=30)
    assert claimed["task_id"] == task["id"]
    assert claimed["plan"]["goal"] == task["goal"]
    assert claimed["attempt"] == 1
    assert claimed["progress"] == 0
    assert "registered typed capabilities" in claimed["notice"]
    assert claim_next_task("worker-b") is None


def test_local_or_external_actions_never_enter_worker_queue(monkeypatch, tmp_path):
    task = setup_task(monkeypatch, tmp_path)
    unsafe = plan_for()
    unsafe["steps"][0]["tool"] = "install_local_software"
    unsafe["steps"][0]["execution_zone"] = "local_device"
    unsafe["steps"][0]["approval_required"] = True
    with pytest.raises(ValueError, match="Only cloud-workspace"):
        save_reviewed_plan("user-one", task["id"], unsafe)


def test_plan_must_match_saved_goal(monkeypatch, tmp_path):
    task = setup_task(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="match the saved task goal"):
        save_reviewed_plan("user-one", task["id"], plan_for("Different task"))


def test_worker_lease_heartbeat_and_completion(monkeypatch, tmp_path):
    task = setup_task(monkeypatch, tmp_path)
    saved = save_reviewed_plan("user-one", task["id"], plan_for())
    approve_reviewed_plan("user-one", task["id"], saved["plan_hash"])
    claimed = claim_next_task("worker-a", lease_seconds=30)

    with pytest.raises(QueueConflict, match="does not own"):
        heartbeat_task("worker-b", task["id"], 10, "Working")

    heartbeat = heartbeat_task("worker-a", task["id"], 35, "Created project skeleton")
    assert heartbeat["progress"] == 35
    with pytest.raises(ValueError, match="backwards"):
        heartbeat_task("worker-a", task["id"], 20, "Regressed progress")

    finished = finish_task("worker-a", task["id"], "Project files and tests are ready.")
    assert finished["state"] == "completed"
    assert finished["progress"] == 100


def test_completed_task_cannot_be_claimed_again(monkeypatch, tmp_path):
    task = setup_task(monkeypatch, tmp_path)
    saved = save_reviewed_plan("user-one", task["id"], plan_for())
    approve_reviewed_plan("user-one", task["id"], saved["plan_hash"])
    claim_next_task("worker-a")
    finish_task("worker-a", task["id"], "Done.")
    assert claim_next_task("worker-b") is None


def test_plan_storage_is_user_scoped(monkeypatch, tmp_path):
    task = setup_task(monkeypatch, tmp_path)
    with pytest.raises(TaskNotFound):
        save_reviewed_plan("other-user", task["id"], plan_for())


def test_task_history_tracks_plan_approval_claim_and_progress(monkeypatch, tmp_path):
    from nova_cloud.task_store import get_task

    task = setup_task(monkeypatch, tmp_path)
    saved = save_reviewed_plan("user-one", task["id"], plan_for())
    assert get_task("user-one", task["id"])["status"] == "awaiting_approval"
    approve_reviewed_plan("user-one", task["id"], saved["plan_hash"])
    queued = get_task("user-one", task["id"])
    assert queued["status"] == "queued"
    assert queued["worker_claimed"] is False
    claim_next_task("worker-a")
    running = get_task("user-one", task["id"])
    assert running["worker_claimed"] is True
    heartbeat_task("worker-a", task["id"], 50, "Halfway through the task")
    assert get_task("user-one", task["id"])["progress"] == 50
    finish_task("worker-a", task["id"], "Finished.")
    completed = get_task("user-one", task["id"])
    assert completed["status"] == "completed"
    assert completed["progress"] == 100
    assert [event["type"] for event in completed["events"]] == [
        "received", "plan_ready", "approved", "claimed", "progress", "completed"
    ]


def test_queued_task_can_be_cancelled_before_worker_claim(monkeypatch, tmp_path):
    from nova_cloud.task_store import cancel_task, get_task

    task = setup_task(monkeypatch, tmp_path)
    saved = save_reviewed_plan("user-one", task["id"], plan_for())
    approve_reviewed_plan("user-one", task["id"], saved["plan_hash"])
    cancelled = cancel_task("user-one", task["id"])
    assert cancelled["status"] == "cancelled"
    assert claim_next_task("worker-a") is None
    assert get_task("user-one", task["id"])["status"] == "cancelled"



@pytest.mark.parametrize(
    "mutate",
    [
        lambda plan: plan["steps"][0]["arguments"].update({"shell": "whoami"}),
        lambda plan: plan["steps"][0]["arguments"].update({"project_name": "", "language": "python"}),
        lambda plan: plan["steps"][0].update({"approval_required": True}),
        lambda plan: plan["steps"][0].update({"id": 2}),
        lambda plan: plan["steps"][0].update({"execution_zone": "local_device"}),
        lambda plan: plan.update({"unexpected": "field"}),
    ],
)
def test_queue_revalidates_forged_or_malformed_plan(monkeypatch, tmp_path, mutate):
    task = setup_task(monkeypatch, tmp_path)
    forged = plan_for()
    mutate(forged)
    with pytest.raises(ValueError):
        save_reviewed_plan("user-one", task["id"], forged)
    assert claim_next_task("worker-a") is None


def test_queue_rejects_wrong_tool_argument_schema(monkeypatch, tmp_path):
    task = setup_task(monkeypatch, tmp_path)
    malformed = plan_for()
    malformed["steps"][0]["tool"] = "research"
    with pytest.raises(ValueError):
        save_reviewed_plan("user-one", task["id"], malformed)


def test_running_task_cancellation_is_cooperative_and_blocks_completion(monkeypatch, tmp_path):
    from nova_cloud.task_store import cancel_task, get_task
    task = setup_task(monkeypatch, tmp_path)
    saved = save_reviewed_plan("user-one", task["id"], plan_for())
    approve_reviewed_plan("user-one", task["id"], saved["plan_hash"])
    claim_next_task("worker-a")
    requested = cancel_task("user-one", task["id"])
    assert requested["status"] == "cancel_requested"
    assert requested["worker_claimed"] is True
    heartbeat = heartbeat_task("worker-a", task["id"], 55, "Reached a safe checkpoint")
    assert heartbeat["cancellation_requested"] is True
    with pytest.raises(QueueConflict, match="non-cancelled"):
        finish_task("worker-a", task["id"], "Should not complete after cancellation.")
    acknowledged = acknowledge_cancellation("worker-a", task["id"])
    assert acknowledged["state"] == "cancelled"
    assert get_task("user-one", task["id"])["status"] == "cancelled"
    assert claim_next_task("worker-b") is None


def test_only_owning_worker_can_acknowledge_cancellation(monkeypatch, tmp_path):
    from nova_cloud.task_store import cancel_task
    task = setup_task(monkeypatch, tmp_path)
    saved = save_reviewed_plan("user-one", task["id"], plan_for())
    approve_reviewed_plan("user-one", task["id"], saved["plan_hash"])
    claim_next_task("worker-a")
    cancel_task("user-one", task["id"])
    with pytest.raises(QueueConflict, match="does not own"):
        acknowledge_cancellation("worker-b", task["id"])



def test_worker_event_history_is_bounded():
    from nova_cloud.worker_queue import MAX_TASK_EVENTS, _event

    events = [{"at": "old", "type": "progress", "message": str(index)} for index in range(MAX_TASK_EVENTS + 10)]
    encoded = _event(events, "progress", "latest")
    retained = json.loads(encoded)
    assert len(retained) == MAX_TASK_EVENTS
    assert retained[-1]["message"] == "latest"


def test_queue_rejects_cloud_capabilities_without_implemented_handlers(monkeypatch, tmp_path):
    task = setup_task(monkeypatch, tmp_path)
    unsupported = plan_for()
    unsupported["steps"][0]["tool"] = "create_document"
    unsupported["steps"][0]["arguments"] = {"title": "Notes", "brief": "Create notes."}
    with pytest.raises(ValueError, match="Only cloud-workspace capabilities"):
        save_reviewed_plan("user-one", task["id"], unsupported)
    assert claim_next_task("worker-a") is None


def test_queue_rejects_multiple_steps_until_multi_project_delivery_is_supported(monkeypatch, tmp_path):
    task = setup_task(monkeypatch, tmp_path)
    plan = plan_for()
    second = dict(plan["steps"][0])
    second["id"] = 2
    plan["steps"].append(second)
    with pytest.raises(ValueError, match="exactly one project-generation step"):
        save_reviewed_plan("user-one", task["id"], plan)
