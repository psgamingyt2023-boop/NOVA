import threading

from app.agent.task_supervisor import TaskSupervisor


def test_supervisor_allows_action_when_user_is_idle():
    supervisor = TaskSupervisor(idle_seconds=1, idle_probe=lambda: 5)
    assert supervisor.wait_for_permission() is True


def test_supervisor_stops_without_allowing_action():
    supervisor = TaskSupervisor(idle_seconds=1, idle_probe=lambda: 0)
    supervisor.stop()
    assert supervisor.wait_for_permission() is False
    assert supervisor.stopped


def test_supervisor_pause_then_resume():
    values = iter([0, 5])
    supervisor = TaskSupervisor(idle_seconds=1, poll_seconds=0.05, idle_probe=lambda: next(values, 5))
    supervisor.pause()
    result = []
    thread = threading.Thread(target=lambda: result.append(supervisor.wait_for_permission()))
    thread.start()
    supervisor.resume()
    thread.join(timeout=1)
    assert not thread.is_alive()
    assert result == [True]


def test_supervisor_fails_closed_when_idle_probe_errors():
    supervisor = TaskSupervisor(idle_seconds=1, idle_probe=lambda: (_ for _ in ()).throw(OSError("probe failed")))
    supervisor.stop()
    assert supervisor.wait_for_permission() is False
