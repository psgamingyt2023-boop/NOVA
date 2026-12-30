"""Outward actions: the ones that cannot be taken back.

A sent message, a deleted email, an accepted invitation. AUTONOMY_FLOOR.md §2
keeps all of these off the unattended allow-list forever, so they are card-only
in every mode: the switch has to be on, and there has to be an approved card
naming the exact recipient, message or event. No mode, no permission memory and
no earlier approval ever stands in for that card.

This module is also the answer to a hole that existed in the fork before it: the
proactive agent had its own SQLite approval store and its own executors, so an
"approved" action there could leave the machine without ever meeting the floor.
The store still queues proposals; the authority to execute now lives only here.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from ultron.autonomy.approvals import ApprovalStore
from ultron.autonomy.log import ActionLog, ActionLogError
from ultron.autonomy.settings import AutonomySettings

#: Every action that reaches another person or another system. Card-only, always.
OUTWARD_ACTIONS = {
    "sms_send",
    "sms_draft_reply",
    "email_delete",
    "email_archive",
    "calendar_accept",
    "calendar_decline",
}

#: Where the exact thing lives inside a queued action's payload.
TARGET_FIELDS = {
    "sms_send": "contact",
    "sms_draft_reply": "contact",
    "email_delete": "message_id",
    "email_archive": "message_id",
    "calendar_accept": "event_id",
    "calendar_decline": "event_id",
}

OUTWARD_KIND = "outward"


class OutwardRefused(ActionLogError):
    """This cannot leave the machine, and the message says why."""


def outward_target(action_type: str, payload: dict[str, Any]) -> str:
    """The exact thing the card has to name, e.g. ``sms_send:+919355270804``."""
    field = TARGET_FIELDS.get(action_type)
    value = str(payload.get(field, "")).strip() if field else ""
    if not value:
        raise OutwardRefused(f"{action_type} does not say which {field or 'thing'} it is for")
    return f"{action_type}:{value}"


class OutwardGate:
    """The only way an outward action runs."""

    def __init__(
        self,
        base_dir: str | os.PathLike[str] | None = None,
        *,
        settings: AutonomySettings | None = None,
        approvals: ApprovalStore | None = None,
        log: ActionLog | None = None,
    ) -> None:
        self.settings = settings or AutonomySettings(base_dir)
        self.approvals = approvals or ApprovalStore(self.settings.base)
        self.log = log or ActionLog(self.settings.base)

    # ------------------------------------------------------------------ asking

    def ask(self, action_type: str, payload: dict[str, Any], *, summary: str = "", reason: str = "") -> dict[str, Any]:
        """Put the exact recipient or item on a card."""
        if action_type not in OUTWARD_ACTIONS:
            raise OutwardRefused(f"{action_type} is not an outward action")
        target = outward_target(action_type, payload)
        return self.approvals.ask(OUTWARD_KIND, target, summary=summary, reason=reason)

    # ----------------------------------------------------------------- running

    def execute(
        self,
        action_type: str,
        payload: dict[str, Any],
        run: Callable[[], Any],
        *,
        approval_id: str | None = None,
    ) -> tuple[bool, str]:
        """Run it, or refuse with a reason he can read. Never silent."""
        if action_type not in OUTWARD_ACTIONS:
            return False, self._refuse(action_type, "", f"{action_type} is not an outward action")
        try:
            target = outward_target(action_type, payload)
        except OutwardRefused as exc:
            return False, self._refuse(action_type, "", str(exc))

        if not self.settings.enabled:
            return False, self._refuse(action_type, target, "the autonomy switch is off")

        card = self._approved_card(target, approval_id)
        if card is None:
            return False, self._refuse(
                action_type,
                target,
                "this reaches another person or system, so it needs his approval on a card naming it",
            )

        # Consume before running: an approval is good for one send, not for a retry loop.
        self.approvals.consume(card["id"])
        self.log.record_external(
            OUTWARD_KIND,
            target,
            summary=f"ran {action_type} after his approval",
            why_not_undoable="a message that has left cannot be taken back",
        )
        try:
            run()
        except Exception as exc:  # noqa: BLE001 - the caller turns this into a result
            self.log.record_external(
                OUTWARD_KIND,
                target,
                summary=f"{action_type} failed: {type(exc).__name__}: {exc}",
                why_not_undoable="a failed send changed nothing",
            )
            return False, f"{action_type} failed: {exc}"
        return True, f"{action_type} done: {target}"

    # ------------------------------------------------------------------ helpers

    def _approved_card(self, target: str, approval_id: str | None) -> dict[str, Any] | None:
        if approval_id:
            try:
                card = self.approvals.get(approval_id)
            except ActionLogError:
                card = None
            if card and card.get("kind") == OUTWARD_KIND and card.get("target") == target:
                if self.approvals.state(card) == "allowed":
                    return card
        return self.approvals.allowed_for(OUTWARD_KIND, target)

    def _refuse(self, action_type: str, target: str, reason: str) -> str:
        try:
            self.log.record_external(
                OUTWARD_KIND,
                target or action_type,
                summary=f"refused: {reason}",
                why_not_undoable=reason,
                refused=True,
            )
        except ActionLogError:
            pass
        return f"refused: {reason}"


def default_gate(base_dir: str | os.PathLike[str] | None = None) -> OutwardGate:
    return OutwardGate(base_dir)
