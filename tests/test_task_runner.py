"""A goal becomes a plan, the plan runs step by step, and nothing is skipped."""
import json

import pytest

from app.brain.contracts import Risk, ToolSpec
from app.brain.orchestrator import ToolRegistry
from app.core.task_runner import (DONE, FAILED, FINISHED, PAUSED, WAITING, PlanError,
                                  Planner, PlanStore, Runner, Step)


class Counter:
    def __init__(self, failures=0):
        self.calls = []
        self.failures = failures

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if self.failures > 0:
            self.failures -= 1
            raise OSError("the disk said no")
        return "ok"


def registry_with(counter, sensitive_counter=None):
    registry = ToolRegistry()
    registry.register(ToolSpec(
        name="list_folder", description="List a folder.", risk=Risk.READ_ONLY,
        validate=lambda args: {"path": str(args.get("path", "~"))},
        handler=counter))
    registry.register(ToolSpec(
        name="move_file", description="Move a file.", risk=Risk.SENSITIVE,
        validate=lambda args: {"source": str(args.get("source", "")),
                               "destination": str(args.get("destination", ""))},
        handler=sensitive_counter or Counter()))
    return registry


def asker(steps):
    return lambda prompt: json.dumps(steps)


def test_the_plan_is_written_down_and_shown_before_anything_runs(tmp_path):
    counter = Counter()
    store = PlanStore(tmp_path / "plans.sqlite3")
    events = []
    planner = Planner(registry_with(counter),
                      ask=asker([{"tool": "list_folder", "args": {"path": "~/Downloads"},
                                  "why": "see what is there"}]))
    plan = planner.plan("what is in my downloads")
    runner = Runner(store, registry_with(counter), on_event=events.append)
    runner.start(plan)
    assert counter.calls == [], "a step ran before the plan was shown"
    assert events[0]["kind"] == "plan"
    assert events[0]["steps"] == ["1. list_folder(path=/Downloads)".replace("/Downloads", "~/Downloads")]
    assert store.load(plan.plan_id) is not None


def test_a_tool_that_does_not_exist_is_a_hard_failure_with_its_name(tmp_path):
    planner = Planner(registry_with(Counter()),
                      ask=asker([{"tool": "send_email", "args": {}, "why": "x"}]))
    with pytest.raises(PlanError) as error:
        planner.plan("email the invoice")
    assert "send_email" in str(error.value)
    assert "Nothing was run" in str(error.value)


def test_steps_run_in_order_and_each_one_keeps_its_result(tmp_path):
    counter = Counter()
    store = PlanStore(tmp_path / "plans.sqlite3")
    planner = Planner(registry_with(counter),
                      ask=asker([{"tool": "list_folder", "args": {"path": "~/a"}},
                                 {"tool": "list_folder", "args": {"path": "~/b"}}]))
    plan = planner.plan("look in two folders")
    runner = Runner(store, registry_with(counter))
    runner.start(plan)
    done = runner.run(plan.plan_id)
    assert [step.status for step in done.steps] == [DONE, DONE]
    assert [call["path"] for call in counter.calls] == ["~/a", "~/b"]
    assert all(step.result == "ok" for step in done.steps)
    assert done.status == FINISHED


def test_a_destructive_step_waits_for_a_yes_and_shows_what_it_will_do(tmp_path):
    sensitive = Counter()
    store = PlanStore(tmp_path / "plans.sqlite3")
    events = []
    planner = Planner(registry_with(Counter(), sensitive),
                      ask=asker([{"tool": "move_file",
                                  "args": {"source": "~/a.txt", "destination": "~/b.txt"}}]))
    plan = planner.plan("move that file")
    asked = {}

    def refuse(payload):
        asked.update(payload)
        return False

    runner = Runner(store, registry_with(Counter(), sensitive),
                    on_event=events.append, on_confirm=refuse)
    runner.start(plan)
    paused = runner.run(plan.plan_id)
    assert sensitive.calls == [], "a destructive step ran without a yes"
    assert paused.status == PAUSED
    assert paused.steps[0].status == WAITING
    assert "a.txt" in asked["preview"] and "b.txt" in asked["preview"]
    assert any(event["kind"] == "needs_confirmation" for event in events)


def test_a_yes_lets_the_gated_step_run(tmp_path):
    sensitive = Counter()
    store = PlanStore(tmp_path / "plans.sqlite3")
    planner = Planner(registry_with(Counter(), sensitive),
                      ask=asker([{"tool": "move_file",
                                  "args": {"source": "~/a.txt", "destination": "~/b.txt"}}]))
    plan = planner.plan("move that file")
    runner = Runner(store, registry_with(Counter(), sensitive), on_confirm=lambda payload: True)
    runner.start(plan)
    finished = runner.run(plan.plan_id)
    assert finished.status == FINISHED
    assert sensitive.calls, "the approved step never ran"


def test_a_failing_step_gets_one_retry_then_pauses_and_names_itself(tmp_path):
    flaky = Counter(failures=2)
    store = PlanStore(tmp_path / "plans.sqlite3")
    planner = Planner(registry_with(flaky),
                      ask=asker([{"tool": "list_folder", "args": {"path": "~/a"}},
                                 {"tool": "list_folder", "args": {"path": "~/b"}}]))
    plan = planner.plan("two steps")
    runner = Runner(store, registry_with(flaky))
    runner.start(plan)
    paused = runner.run(plan.plan_id)
    assert paused.status == PAUSED
    assert paused.steps[0].status == FAILED
    assert "the disk said no" in paused.steps[0].error
    assert paused.steps[1].status == "pending", "a step was skipped"
    assert len(flaky.calls) == 2, "it should have tried exactly twice"


def test_a_step_that_works_on_the_retry_is_reported_as_done(tmp_path):
    flaky = Counter(failures=1)
    store = PlanStore(tmp_path / "plans.sqlite3")
    planner = Planner(registry_with(flaky),
                      ask=asker([{"tool": "list_folder", "args": {"path": "~/a"}}]))
    plan = planner.plan("one step")
    runner = Runner(store, registry_with(flaky))
    runner.start(plan)
    finished = runner.run(plan.plan_id)
    assert finished.status == FINISHED
    assert finished.steps[0].status == DONE


def test_a_closed_app_resumes_at_the_first_unfinished_step(tmp_path):
    counter = Counter()
    store = PlanStore(tmp_path / "plans.sqlite3")
    planner = Planner(registry_with(counter),
                      ask=asker([{"tool": "list_folder", "args": {"path": "~/a"}},
                                 {"tool": "list_folder", "args": {"path": "~/b"}}]))
    plan = planner.plan("two steps")
    # Pretend the first step already ran in an earlier session.
    plan.steps[0].status = DONE
    plan.steps[0].result = "ok"
    store.save(plan)
    runner = Runner(store, registry_with(counter))
    finished = runner.run(plan.plan_id)
    assert finished.status == FINISHED
    assert [call["path"] for call in counter.calls] == ["~/b"], "it started over"


def test_the_history_view_shows_every_step_and_its_outcome(tmp_path):
    counter = Counter()
    store = PlanStore(tmp_path / "plans.sqlite3")
    planner = Planner(registry_with(counter),
                      ask=asker([{"tool": "list_folder", "args": {"path": "~/a"}}]))
    plan = planner.plan("one step")
    runner = Runner(store, registry_with(counter))
    runner.start(plan)
    runner.run(plan.plan_id)
    history = runner.history(plan.plan_id)
    assert history[0]["tool"] == "list_folder"
    assert history[0]["status"] == DONE
    assert history[0]["result"] == "ok"


def test_every_step_reaches_the_audit_log(tmp_path):
    from app.core.audit_log import AuditLog

    counter = Counter()
    audit = AuditLog(tmp_path / "audit")
    store = PlanStore(tmp_path / "plans.sqlite3")
    planner = Planner(registry_with(counter),
                      ask=asker([{"tool": "list_folder", "args": {"path": "~/a"}}]))
    plan = planner.plan("one step")
    runner = Runner(store, registry_with(counter), audit=audit)
    runner.start(plan)
    runner.run(plan.plan_id)
    text = audit.text_path.read_text(encoding="utf-8")
    assert "task_plan" in text
    assert "task_step" in text
    assert "task_finished" in text


def test_the_planner_may_only_offer_real_tools(tmp_path):
    planner = Planner(registry_with(Counter()), ask=asker([]))
    names = planner.tool_names()
    assert "list_folder" in names and "move_file" in names
    assert "send_email" not in names
    prompt = planner.prompt("tidy downloads")
    assert "move_file" in prompt
    assert "Answer with a JSON array" in prompt


def test_a_plan_with_no_steps_is_refused(tmp_path):
    planner = Planner(registry_with(Counter()), ask=lambda prompt: "[]")
    with pytest.raises(PlanError) as error:
        planner.plan("do something impossible")
    assert "could not find a way" in str(error.value)


def test_bad_arguments_are_refused_before_anything_runs(tmp_path):
    planner = Planner(registry_with(Counter()),
                      ask=asker([{"tool": "list_folder", "args": "not an object"}]))
    with pytest.raises(PlanError) as error:
        planner.plan("x")
    assert "arguments" in str(error.value)


def test_a_retry_of_a_failed_step_starts_where_it_stopped(tmp_path):
    flaky = Counter(failures=2)
    store = PlanStore(tmp_path / "plans.sqlite3")
    planner = Planner(registry_with(flaky),
                      ask=asker([{"tool": "list_folder", "args": {"path": "~/a"}}]))
    plan = planner.plan("one step")
    runner = Runner(store, registry_with(flaky))
    runner.start(plan)
    runner.run(plan.plan_id)
    finished = runner.retry_step(plan.plan_id, 0)
    assert finished.status == FINISHED
    assert finished.steps[0].status == DONE
