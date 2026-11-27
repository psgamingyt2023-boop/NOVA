from app.agent.executor import AgentExecutor, AgentStep
from app.agent.task_supervisor import TaskSupervisor


def test_executor_runs_only_registered_structured_actions():
    calls = []
    executor = AgentExecutor(
        {"greet": lambda name: calls.append(name) or f"Hello {name}"},
        supervisor=TaskSupervisor(idle_probe=lambda: 10),
    )
    result = executor.run([AgentStep("greet", {"name": "Sir"})])
    assert result.status == "completed"
    assert result.completed[0]["result"] == "Hello Sir"
    assert calls == ["Sir"]


def test_executor_rejects_unknown_action_without_running_it():
    calls = []
    executor = AgentExecutor(
        {"safe": lambda: calls.append("ran")},
        supervisor=TaskSupervisor(idle_probe=lambda: 10),
    )
    result = executor.run([AgentStep("run_shell", {"command": "whoami"})])
    assert result.status == "rejected"
    assert calls == []


def test_executor_requires_explicit_approval_for_sensitive_steps():
    calls = []
    step = AgentStep("install_package", {"name": "example"}, "Install software", True)
    executor = AgentExecutor(
        {"install_package": lambda name: calls.append(name)},
        supervisor=TaskSupervisor(idle_probe=lambda: 10),
        approve=lambda candidate: False,
    )
    result = executor.run([step])
    assert result.status == "approval_denied"
    assert calls == []


def test_executor_stops_before_next_action():
    calls = []
    supervisor = TaskSupervisor(idle_probe=lambda: 10)
    executor = AgentExecutor({"safe": lambda: calls.append("ran")}, supervisor=supervisor)
    supervisor.stop()
    result = executor.run([AgentStep("safe"), AgentStep("safe")])
    assert result.status == "stopped"
    assert calls == []


def test_executor_reports_handler_failure_without_claiming_success():
    def fail():
        raise OSError("device unavailable")

    executor = AgentExecutor(
        {"device_update": fail},
        supervisor=TaskSupervisor(idle_probe=lambda: 10),
        approve=lambda step: True,
    )
    result = executor.run([
        AgentStep("device_update", description="Update connected device", requires_approval=True)
    ])
    assert result.status == "failed"
    assert result.failed_step == 1
    assert "device unavailable" in result.message
    assert result.completed == []


def test_executor_rejects_oversized_plan_before_running_actions():
    calls = []
    executor = AgentExecutor(
        {"safe": lambda: calls.append("ran")},
        supervisor=TaskSupervisor(idle_probe=lambda: 10),
        max_steps=2,
    )
    result = executor.run(AgentStep("safe") for _ in range(3))
    assert result.status == "rejected"
    assert "2-step safety limit" in result.message
    assert calls == []


def test_executor_rejects_malformed_step_arguments():
    executor = AgentExecutor(
        {"safe": lambda **kwargs: kwargs},
        supervisor=TaskSupervisor(idle_probe=lambda: 10),
    )
    result = executor.run([AgentStep("safe", arguments="not a mapping")])
    assert result.status == "rejected"
    assert "mapping" in result.message


def test_supervisor_exposes_pause_state_and_resume_clears_it():
    supervisor = TaskSupervisor(idle_probe=lambda: 10)
    assert supervisor.paused is False
    supervisor.pause()
    assert supervisor.paused is True
    supervisor.resume()
    assert supervisor.paused is False
