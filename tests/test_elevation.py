"""Elevation: asked once, default not elevated, per-step, and never silent."""
import pytest

from app.core import elevation


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_STATE_DIR", str(tmp_path))
    yield


def test_it_asks_once_and_remembers_the_answer():
    assert elevation.startup_choice() == ""
    assert elevation.should_offer(already_elevated=False) is True
    elevation.set_startup_choice(elevation.NORMAL)
    assert elevation.startup_choice() == "normal"
    assert elevation.should_offer(already_elevated=False) is False


def test_it_never_asks_an_already_elevated_process():
    assert elevation.should_offer(already_elevated=True) is False


def test_the_default_is_not_elevated_and_says_why():
    assert elevation.recommended_choice() == elevation.NORMAL
    text = elevation.offer_text()
    assert "one prompt" in text
    assert "cannot raise itself silently" in text
    assert "a model mistake would have full power" in text


def test_a_declined_prompt_is_a_named_failure_not_a_partial_success():
    with pytest.raises(elevation.ElevationDeclined) as error:
        elevation.request_step_elevation("restart the print spooler",
                                         confirm=lambda description: False)
    assert "Administrator rights were not granted" in str(error.value)
    assert "has not continued" in str(error.value)


def test_an_accepted_prompt_does_not_claim_silence(monkeypatch):
    seen = {}

    def fake_relaunch(argv=None):
        seen["called"] = True
        return True

    monkeypatch.setattr(elevation, "relaunch_elevated", fake_relaunch)
    assert elevation.request_step_elevation("x", confirm=lambda description: True) is True
    assert seen.get("called") is True


def test_the_indicator_is_visible_only_when_elevated():
    assert elevation.indicator_text(already_elevated=False) == ""
    assert "ELEVATED" in elevation.indicator_text(already_elevated=True)


def test_no_shipped_tool_requires_admin_today_but_the_path_exists():
    assert elevation.needs_admin("move_file") is False
    assert elevation.ADMIN_TOOLS == {} or all(
        reason for reason in elevation.ADMIN_TOOLS.values())


def test_a_refused_elevation_fails_the_step_with_the_privilege_named(tmp_path, monkeypatch):
    """The runner stops with a clear message instead of quietly skipping."""
    from app.brain.contracts import Risk, ToolSpec
    from app.brain.orchestrator import ToolRegistry
    from app.core.task_runner import PlanStore, Runner, Step, Plan

    registry = ToolRegistry()
    registry.register(ToolSpec(
        name="restart_spooler", description="Restart the print spooler.",
        risk=Risk.DESTRUCTIVE, validate=lambda args: {}, handler=lambda: "restarted"))
    monkeypatch.setitem(elevation.ADMIN_TOOLS, "restart_spooler",
                        "Restarting a Windows service needs administrator rights.")
    store = PlanStore(tmp_path / "plans.sqlite3")
    plan = Plan(plan_id="plan-test", goal="restart the spooler",
                steps=[Step(index=0, tool="restart_spooler", args={})])
    store.save(plan)

    def refuse(description):
        return False

    # The destructive step is approved first, then the elevation prompt is refused:
    # the second answer is the one under test.
    runner = Runner(store, registry, on_confirm=lambda payload: True,
                    elevation_confirm=refuse)
    finished = runner.run(plan.plan_id)
    assert finished.steps[0].status == "failed"
    assert "Administrator rights were not granted" in finished.steps[0].error
