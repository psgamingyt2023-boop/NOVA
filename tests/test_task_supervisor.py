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


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_a_plan_that_hangs_stops_at_its_deadline():
    from app.agent.task_supervisor import TaskSupervisor

    clock = _Clock()
    supervisor = TaskSupervisor(idle_seconds=0, poll_seconds=0.05,
                                idle_probe=lambda: 10.0, max_seconds=60, clock=clock)
    supervisor.start_clock()
    assert supervisor.stopped is False
    clock.now += 61.0
    assert supervisor.stopped is True
    assert supervisor.expired is True
    assert supervisor.wait_for_permission() is False


def test_no_deadline_means_no_deadline():
    from app.agent.task_supervisor import TaskSupervisor

    clock = _Clock()
    supervisor = TaskSupervisor(idle_seconds=0, poll_seconds=0.05,
                                idle_probe=lambda: 10.0, clock=clock)
    supervisor.start_clock()
    clock.now += 10_000.0
    assert supervisor.stopped is False
    assert supervisor.expired is False
