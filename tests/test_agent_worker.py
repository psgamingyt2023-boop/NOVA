from app.agent.planner import parse_plan
from app.agent.worker import AgentExecutionWorker


def test_execution_worker_can_be_constructed_with_a_valid_plan():
    plan = parse_plan('{"summary":"List windows","steps":[{"action":"list_windows","arguments":{},"description":"List visible windows"}]}')
    worker = AgentExecutionWorker(plan)
    assert worker.plan is plan
    assert worker.supervisor.stopped is False
    worker.stop()
    assert worker.supervisor.stopped is True
