"""A run he cannot watch is a run he has to trust blindly.

Every step now says what it is doing before it does it, so the cursor and the
caption follow an autonomous run the same way they follow a single command.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.core.task_runner import RUNNING, Plan, Runner, Step


class _Handler:
    def __init__(self, calls):
        self.calls = calls

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return "done"


class _Spec:
    risk = "reversible"


class _Registry:
    def __init__(self, calls):
        self.calls = calls

    def get(self, tool):
        handler = _Handler(self.calls)
        return type("S", (), {"risk": _Spec.risk, "handler": handler})()


def _runner(tmp_path, announced, calls):
    from app.core.task_runner import PlanStore

    store = PlanStore(tmp_path / "plans.sqlite3")
    plan = Plan(plan_id="p1", goal="test", status=RUNNING,
                steps=[Step(index=0, tool="open_app", args={"target": "chrome"})])
    store.save(plan)
    return Runner(store, _Registry(calls),
                  action_notifier=lambda tool, args: announced.append((tool, dict(args))))


def test_each_step_is_announced_before_it_runs(tmp_path):
    announced, calls = [], []
    runner = _runner(tmp_path, announced, calls)
    runner.run_next("p1")
    assert announced == [("open_app", {"target": "chrome"})]
    assert calls == [{"target": "chrome"}], "the handler should still have run"


def test_a_broken_notifier_never_stops_the_step(tmp_path):
    from app.core.task_runner import PlanStore

    store = PlanStore(tmp_path / "plans.sqlite3")
    plan = Plan(plan_id="p2", goal="test", status=RUNNING,
                steps=[Step(index=0, tool="open_app", args={"target": "chrome"})])
    store.save(plan)
    calls = []
    runner = Runner(store, _Registry(calls),
                    action_notifier=lambda tool, args: (_ for _ in ()).throw(RuntimeError("no")))
    runner.run_next("p2")
    assert calls == [{"target": "chrome"}]
