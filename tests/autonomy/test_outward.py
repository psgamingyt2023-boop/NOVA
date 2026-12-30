"""Outward actions are card-only, and the old proactive executor cannot bypass that.

The fork already had a proactive agent with its own SQLite approval store and its
own executors for sending messages, deleting mail and answering invitations. This
is what stops that path from leaving the machine without meeting the floor.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from ultron.autonomy import AutonomySettings
from ultron.autonomy.outward import OUTWARD_ACTIONS, OutwardRefused, default_gate, outward_target
from ultron.tools import proactive_tools as pt
from ultron.tools.approval_store import PendingAction

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture()
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NOVA_AUTONOMY_DIR", str(tmp_path / "autonomy"))
    settings = AutonomySettings(tmp_path / "autonomy")
    sent: list[str] = []
    monkeypatch.setattr(pt, "_exec_sms_send", lambda payload: (sent.append(payload["contact"]), (True, "sent"))[1])
    action = PendingAction(
        id="a1",
        action_type="sms_send",
        description="Reply to Riya about Saturday",
        payload={"contact": "+919000000001", "body": "Yes, Saturday works."},
        permission_key="sms_send:+919000000001",
        tier="confirm",
    )
    return settings, sent, action


class FakeStore:
    def __init__(self, action: PendingAction) -> None:
        self.action = action
        self.statuses: dict[str, str] = {}

    def list_approved(self):
        return [self.action]

    def update_status(self, action_id: str, status: str) -> None:
        self.statuses[action_id] = status

    def get_action(self, action_id: str):
        return self.action if action_id == self.action.id else None

    def set_permission(self, *args, **kwargs) -> None:
        return None


def _run(action: PendingAction) -> str:
    return pt.ExecutePendingActionsTool(store=FakeStore(action)).execute().content


def test_switch_off_sends_nothing(rig) -> None:
    settings, sent, action = rig
    content = _run(action)
    assert sent == []
    assert "switch is off" in content


def test_on_but_with_no_card_sends_nothing(rig) -> None:
    settings, sent, action = rig
    settings.set_by_user(enabled=True, mode="allowed")
    content = _run(action)
    assert sent == []
    assert "needs his approval" in content


def test_a_card_for_another_number_does_not_work(rig) -> None:
    settings, sent, action = rig
    settings.set_by_user(enabled=True, mode="allowed")
    gate = default_gate()
    wrong = gate.ask("sms_send", {"contact": "+919000000099"})
    gate.approvals.decide(wrong["id"], "allow")
    _run(action)
    assert sent == []


def test_the_right_card_sends_once_and_only_once(rig) -> None:
    settings, sent, action = rig
    settings.set_by_user(enabled=True, mode="allowed")
    gate = default_gate()
    card = gate.ask("sms_send", action.payload, summary=action.description)
    gate.approvals.decide(card["id"], "allow")

    assert "done" in _run(action)
    assert sent == ["+919000000001"]
    _run(action)
    assert sent == ["+919000000001"], "an approval is good for one send"


def test_his_answer_in_the_old_queue_creates_the_card(rig) -> None:
    settings, sent, action = rig
    settings.set_by_user(enabled=True, mode="allowed")
    pt.RecordDecisionTool(store=FakeStore(action)).execute(action_id="a1", approved=True)
    _run(action)
    assert sent == ["+919000000001"]


def test_a_denial_in_the_old_queue_sends_nothing(rig) -> None:
    settings, sent, action = rig
    settings.set_by_user(enabled=True, mode="allowed")
    pt.RecordDecisionTool(store=FakeStore(action)).execute(action_id="a1", approved=False)
    _run(action)
    assert sent == []


def test_every_outward_action_needs_a_named_target() -> None:
    for action_type in OUTWARD_ACTIONS:
        with pytest.raises(OutwardRefused):
            outward_target(action_type, {})


def test_an_unknown_action_type_is_refused(rig) -> None:
    settings, sent, _ = rig
    settings.set_by_user(enabled=True, mode="allowed")
    ok, message = default_gate().execute("rm_rf_everything", {"path": "/"}, lambda: sent.append("boom"))
    assert ok is False
    assert "not an outward action" in message
    assert sent == []


def test_no_other_path_in_the_module_calls_an_executor() -> None:
    """A new call site for _exec_* outside the gated dispatcher fails this test."""
    source = (REPO / "src/ultron/tools/proactive_tools.py").read_text(encoding="utf-8")
    tree = ast.parse(source)

    def enclosing_names(node, parents):
        names = []
        for parent in parents:
            if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.append(parent.name)
        return names

    offenders: list[str] = []
    stack: list[ast.AST] = []

    class Visitor(ast.NodeVisitor):
        def generic_visit(self, node):
            stack.append(node)
            super().generic_visit(node)
            stack.pop()

        def visit_Call(self, node):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name.startswith("_exec_"):
                where = enclosing_names(node, stack)
                if "_run_action" not in where:
                    offenders.append(f"{name} called from {'/'.join(where) or 'module level'}")
            self.generic_visit(node)

    Visitor().visit(tree)
    assert offenders == [], offenders


def test_the_proactive_agent_refuses_to_run_with_nowhere_to_send(tmp_path: Path, monkeypatch) -> None:
    """A proposal he never sees is the thing the audit found, so it does not start."""
    from ultron.agents import proactive_agent

    monkeypatch.setenv("NOVA_AUTONOMY_DIR", str(tmp_path / "autonomy"))
    agent = proactive_agent.ProactiveAgent.__new__(proactive_agent.ProactiveAgent)
    agent._notification_destination = ""
    agent._emit_turn_start = lambda *a, **k: None
    agent._emit_turn_end = lambda *a, **k: None

    result = agent.run("proactive_run")
    assert "no notification channel" in result.content
    assert result.metadata.get("skipped") == "no_notification_destination"


def test_remember_no_longer_saves_a_standing_permission(rig) -> None:
    settings, sent, action = rig
    settings.set_by_user(enabled=True, mode="allowed")
    store = FakeStore(action)
    saved: list[str] = []
    store.set_permission = lambda *a, **k: saved.append(str(a))  # type: ignore[attr-defined]

    result = pt.RecordDecisionTool(store=store).execute(action_id="a1", approved=True, remember=True)
    assert saved == [], "a remembered rule must not be written"
    assert "retired" in result.content
