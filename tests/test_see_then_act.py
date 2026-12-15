"""Look, act, look again: a step that changes nothing is not a success."""
import pytest

from app.brain.contracts import Risk, ToolSpec
from app.brain.orchestrator import ToolRegistry
from app.core import screen_check
from app.core.task_runner import (FAILED, FINISHED, Plan, PlanStore, Runner, Step)


class Frames:
    """A fake screen: the same picture until the step changes it."""

    def __init__(self, changes=True):
        self.changes = changes
        self.calls = 0

    def __call__(self):
        self.calls += 1
        # One frame before the action, one after. Identical when changes=False.
        return "frame-a" if (not self.changes or self.calls % 2 == 1) else "frame-b"


def build(tmp_path, handler, tool="click_screen", changes=True):
    registry = ToolRegistry()
    registry.register(ToolSpec(name=tool, description="act", risk=Risk.SENSITIVE,
                               validate=lambda args: {}, handler=handler))
    store = PlanStore(tmp_path / "plans.sqlite3")
    plan = Plan(plan_id="plan-v", goal="do the thing",
                steps=[Step(index=0, tool=tool, args={})])
    store.save(plan)
    frames = Frames(changes)
    monkeypatch_ok = True
    return registry, store, plan, frames


def run(registry, store, plan, frames, windows=None):
    runner = Runner(store, registry, on_confirm=lambda payload: True,
                    screen_check=frames, windows_check=windows or (lambda: []))
    runner._begin(plan.plan_id)
    return runner.run(plan.plan_id)


def test_a_step_that_changes_the_screen_is_done(tmp_path, monkeypatch):
    monkeypatch.setattr(screen_check, "fingerprint", lambda image: image or "")
    registry, store, plan, frames = build(tmp_path, lambda: "clicked", changes=True)
    finished = run(registry, store, plan, frames)
    assert finished.steps[0].status == "done"
    assert "screen changed" in finished.steps[0].note


def test_a_step_that_changes_nothing_is_not_marked_done(tmp_path, monkeypatch):
    monkeypatch.setattr(screen_check, "fingerprint", lambda image: image or "")
    registry, store, plan, frames = build(tmp_path, lambda: "clicked", changes=False)
    finished = run(registry, store, plan, frames)
    assert finished.steps[0].status == FAILED
    assert "did not change" in finished.steps[0].error


def test_an_opened_window_counts_as_a_change(tmp_path, monkeypatch):
    monkeypatch.setattr(screen_check, "fingerprint", lambda image: "same")
    titles = iter([["NOVA"], ["NOVA", "Notepad"]])
    registry, store, plan, frames = build(
        tmp_path, lambda: "opened", tool="open_app", changes=False)
    finished = run(registry, store, plan, frames, windows=lambda: next(titles, []))
    assert finished.steps[0].status == "done"
    assert "window list changed" in finished.steps[0].note


def test_with_no_way_to_look_the_step_still_counts(tmp_path, monkeypatch):
    monkeypatch.setattr(screen_check, "fingerprint", lambda image: "")
    registry, store, plan, frames = build(tmp_path, lambda: "clicked", changes=False)
    finished = run(registry, store, plan, frames)
    assert finished.steps[0].status == "done", "unverifiable must not mean failed"


def test_a_file_step_is_not_screen_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(screen_check, "fingerprint",
                        lambda image: pytest.fail("a file step must not grab the screen"))
    registry, store, plan, frames = build(tmp_path, lambda: "moved", tool="move_file")
    finished = run(registry, store, plan, frames)
    assert finished.steps[0].status == "done"
