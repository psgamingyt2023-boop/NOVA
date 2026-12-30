"""Screen actions: card only, every time, and never on an allow-list."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from ultron.autonomy import AutonomyActions, AutonomySettings
from ultron.autonomy.actions import PC_ACTIONS
from ultron.autonomy.approvals import ApprovalStore
from ultron.autonomy.log import ActionLogError
from ultron.autonomy.pc import PcUnavailable
from ultron.autonomy.settings import autonomous_run


class Recorder:
    """A driver that records what it was asked to do, and can be told to fail."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.fail: str = ""

    def _do(self, name: str, *args):
        if self.fail:
            raise PcUnavailable(self.fail)
        self.calls.append((name, *args))
        return f"{name} done"

    def open_app(self, name: str) -> str:
        return self._do("open_app", name)

    def focus_window(self, title: str) -> str:
        return self._do("focus_window", title)

    def type_text(self, text: str) -> str:
        return self._do("type_text", text)

    def press_keys(self, combo: str) -> str:
        return self._do("press_keys", combo)

    def click_at(self, x: int, y: int) -> str:
        return self._do("click_at", x, y)

    def screenshot(self, target: Path) -> str:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"png")
        return self._do("screenshot", str(target))


ARGS = {
    "open_app": {"name": "Notepad"},
    "focus_window": {"title": "Untitled - Notepad"},
    "type_text": {"text": "hello"},
    "press_keys": {"combo": "ctrl+s"},
    "click_at": {"x": 120, "y": 240},
    "screenshot": {},
}


@pytest.fixture()
def rig(tmp_path: Path):
    settings = AutonomySettings(tmp_path / "autonomy")
    settings.set_by_user(enabled=True, mode="allowed")
    approvals = ApprovalStore(tmp_path / "autonomy")
    actions = AutonomyActions(tmp_path / "autonomy", settings=settings, approvals=approvals)
    driver = Recorder()
    actions.driver = driver
    return actions, approvals, driver


def allowed_card(actions: AutonomyActions, approvals: ApprovalStore, kind: str):
    card = actions.ask_for_pc(kind, ARGS[kind], summary=f"{kind} please")
    approvals.decide(card["id"], "allow")
    return card


@pytest.mark.parametrize("kind", PC_ACTIONS)
def test_without_a_card_nothing_runs(rig, kind) -> None:
    actions, _approvals, driver = rig

    with pytest.raises(ActionLogError) as caught:
        actions.pc_action(kind, ARGS[kind])

    assert "card" in str(caught.value)
    assert driver.calls == []


@pytest.mark.parametrize("kind", PC_ACTIONS)
def test_a_card_runs_exactly_that_action(rig, kind) -> None:
    actions, approvals, driver = rig
    card = allowed_card(actions, approvals, kind)

    result = actions.pc_action(kind, ARGS[kind], approval_id=card["id"])

    assert result["done"] is True
    assert driver.calls and driver.calls[0][0] == kind


def test_a_card_is_spent_by_the_one_run(rig) -> None:
    actions, approvals, driver = rig
    card = allowed_card(actions, approvals, "open_app")

    actions.pc_action("open_app", ARGS["open_app"], approval_id=card["id"])
    with pytest.raises(ActionLogError):
        actions.pc_action("open_app", ARGS["open_app"], approval_id=card["id"])

    assert len(driver.calls) == 1


def test_a_card_for_one_action_cannot_run_another(rig) -> None:
    actions, approvals, driver = rig
    card = allowed_card(actions, approvals, "open_app")

    with pytest.raises(ActionLogError) as caught:
        actions.pc_action("press_keys", ARGS["press_keys"], approval_id=card["id"])

    assert "different action" in str(caught.value)
    assert driver.calls == []


def test_a_card_for_one_app_cannot_open_another(rig) -> None:
    actions, approvals, driver = rig
    card = allowed_card(actions, approvals, "open_app")

    with pytest.raises(ActionLogError):
        actions.pc_action("open_app", {"name": "Command Prompt"}, approval_id=card["id"])

    assert driver.calls == []


def test_an_expired_card_cannot_be_used(rig, monkeypatch: pytest.MonkeyPatch) -> None:
    actions, approvals, driver = rig
    card = allowed_card(actions, approvals, "click_at")

    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 601)
    with pytest.raises(ActionLogError):
        actions.pc_action("click_at", ARGS["click_at"], approval_id=card["id"])

    assert driver.calls == []


def test_an_allowed_card_is_not_an_allow_list(rig) -> None:
    """A card he allowed once must not make the same action runnable without one."""
    actions, approvals, driver = rig
    allowed_card(actions, approvals, "press_keys")

    assert approvals.allowed_for("press_keys", "keys:ctrl+s") is not None  # the old habit would find it
    with pytest.raises(ActionLogError):
        actions.pc_action("press_keys", ARGS["press_keys"])

    assert driver.calls == []


def test_allowed_work_mode_does_not_bypass_the_card(rig) -> None:
    actions, approvals, driver = rig
    actions.settings.set_by_user(mode="allowed")
    card = actions.ask_for_pc("open_app", ARGS["open_app"])
    approvals.decide(card["id"], "deny")

    with pytest.raises(ActionLogError):
        actions.pc_action("open_app", ARGS["open_app"], approval_id=card["id"])

    assert driver.calls == []


def test_nothing_runs_unattended_even_with_a_card(rig) -> None:
    actions, approvals, driver = rig
    card = allowed_card(actions, approvals, "open_app")

    with autonomous_run(), pytest.raises(ActionLogError) as caught:
        actions.pc_action("open_app", ARGS["open_app"], approval_id=card["id"])

    assert "unattended" in str(caught.value)
    assert driver.calls == []


def test_a_machine_that_cannot_do_it_says_so_and_logs_it(rig) -> None:
    actions, approvals, driver = rig
    driver.fail = "NOVA cannot see this screen: no display is available"
    card = allowed_card(actions, approvals, "screenshot")

    with pytest.raises(ActionLogError) as caught:
        actions.pc_action("screenshot", {}, approval_id=card["id"])

    assert "no display" in str(caught.value)
    logged = actions.log.entries(limit=5)
    assert any("could not" in (row.get("summary") or "") for row in logged)


def test_the_screenshot_lands_in_the_scratch_folder(rig) -> None:
    actions, approvals, driver = rig
    card = allowed_card(actions, approvals, "screenshot")

    result = actions.pc_action("screenshot", {}, approval_id=card["id"])

    path = Path(result["detail"].rsplit(" ", 1)[-1]) if " to " in result["detail"] else None
    assert driver.calls[0][0] == "screenshot"
    assert actions.scratch in Path(driver.calls[0][1]).parents
    assert Path(driver.calls[0][1]).parent.name == "screens"
    assert path is None or str(actions.scratch) in str(path)


@pytest.mark.parametrize(
    ("kind", "target"),
    [
        ("open_app", "app:Notepad"),
        ("focus_window", "window:Untitled - Notepad"),
        ("type_text", "type:hello"),
        ("press_keys", "keys:ctrl+s"),
        ("click_at", "click:120,240"),
        ("screenshot", "screenshot:this screen"),
    ],
)
def test_the_card_names_exactly_what_it_would_do(rig, kind, target) -> None:
    actions, _approvals, _driver = rig

    card = actions.ask_for_pc(kind, ARGS[kind])

    assert card["target"] == target
    assert card["kind"] == kind
    assert card["args"] == ARGS[kind]


def test_a_card_that_names_nothing_is_refused(rig) -> None:
    actions, _approvals, _driver = rig

    with pytest.raises(ActionLogError):
        actions.ask_for_pc("open_app", {"name": "  "})


def test_it_works_with_the_master_switch_off_because_the_card_is_the_approval(rig) -> None:
    """The switch stops NOVA working alone. It does not stop him asking and allowing."""
    actions, approvals, driver = rig
    actions.settings.set_by_user(enabled=False)
    card = allowed_card(actions, approvals, "open_app")

    result = actions.pc_action("open_app", ARGS["open_app"], approval_id=card["id"])

    assert result["done"] is True
    assert driver.calls == [("open_app", "Notepad")]


def test_what_he_asked_for_runs_without_a_card_and_is_still_logged(rig) -> None:
    """His sentence is the approval: no card, and the exact target still lands in the log."""
    actions, approvals, driver = rig

    result = actions.pc_action("open_app", {"name": "Notepad"}, attended=True)

    assert result["done"] is True
    assert driver.calls == [("open_app", "Notepad")]
    assert approvals.pending() == []  # no card was made
    logged = actions.log.entries(limit=5)
    assert any(row.get("target") == "app:Notepad" and row.get("kind") == "screen" for row in logged)


def test_attended_is_still_never_unattended(rig) -> None:
    actions, _approvals, driver = rig

    with autonomous_run(), pytest.raises(ActionLogError):
        actions.pc_action("open_app", {"name": "Notepad"}, attended=True)

    assert driver.calls == []


def test_undoing_and_outward_actions_have_no_attended_path() -> None:
    """Deleting, writing, sending and spending keep their card even when he names them."""
    import inspect

    for name in ("write_text", "delete_file", "ask_for_write"):
        assert "attended" not in inspect.signature(getattr(AutonomyActions, name)).parameters, name
