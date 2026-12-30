"""Read the action log, and undo what can be undone.

Two endpoints, both thin: the rules live in ultron.autonomy.log, so the tray,
the Settings screen and any future scheduler all go through the same code.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ultron.autonomy.approvals import ApprovalStore
from ultron.autonomy.log import ActionLog, ActionLogError, UndoRefused
from ultron.autonomy.selfcheck import run_gate_selfcheck
from ultron.autonomy.settings import AutonomySettings


class SettingsChange(BaseModel):
    """A change from his tray or Settings screen."""

    enabled: bool | None = None
    mode: str | None = None
    folders: list[str] | None = None


class Decision(BaseModel):
    """His answer to one card: allow or deny."""

    decision: str


def create_autonomy_router(log: ActionLog | None = None) -> APIRouter:
    """Build the autonomy router. Tests pass their own ActionLog."""
    router = APIRouter(prefix="/v1/autonomy", tags=["autonomy"])
    action_log = log or ActionLog()
    settings = AutonomySettings(action_log.base)
    approvals = ApprovalStore(action_log.base)

    @router.get("/settings")
    def read_settings() -> dict:
        """What the switch, the mode and the folders are set to right now."""
        current = settings.load()
        return {
            "enabled": current["enabled"],
            "mode": current["mode"],
            "folders": current["folders"],
            "folder_paths": settings.folder_status(),
            "quiet_only": current["quiet_only"],
            "scheduled_counts_as_unattended": current["scheduled_counts_as_unattended"],
        }

    @router.post("/settings")
    def change_settings(body: SettingsChange) -> dict:
        """Only he changes these, and the action layer refuses while it is running."""
        changes = {k: v for k, v in body.model_dump().items() if v is not None}
        try:
            current = settings.set_by_user(**changes)
        except ActionLogError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"enabled": current["enabled"], "mode": current["mode"], "folders": current["folders"]}

    @router.post("/selfcheck")
    def selfcheck() -> dict:
        """Prove the gate on this PC. A failure turns the switch back off."""
        return run_gate_selfcheck(settings)

    @router.get("/approvals")
    def list_approvals() -> dict:
        """Cards waiting for him. Each one names the exact thing it would do."""
        cards = approvals.pending()
        return {"count": len(cards), "approvals": cards}

    @router.post("/approvals/{approval_id}/decision")
    def decide(approval_id: str, body: Decision) -> dict:
        """Allow once, or no. There is no third answer that carries forward."""
        try:
            approvals.decide(approval_id, body.decision)
        except ActionLogError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"ok": True, "approval_id": approval_id, "decision": body.decision}

    @router.get("/actions")
    def list_actions(limit: int = 50) -> dict:
        """What NOVA did on its own, newest first, with undo state folded in."""
        entries = action_log.entries(limit=max(1, min(limit, 500)))
        return {
            "count": len(entries),
            "actions": [
                {
                    "id": entry["id"],
                    "ts": entry["ts"],
                    "kind": entry["kind"],
                    "target": entry["target"],
                    "summary": entry.get("summary", ""),
                    "undoable": bool(entry.get("undoable")),
                    "undone_at": entry.get("undone_at"),
                    "undo_note": entry.get("undo_note", ""),
                }
                for entry in entries
            ],
        }

    @router.post("/actions/{action_id}/undo")
    def undo_action(action_id: str) -> dict:
        """Put back what one action changed."""
        try:
            row = action_log.undo(action_id)
        except UndoRefused as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ActionLogError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"undone": True, "action_id": action_id, "outcome": row.get("outcome", "")}

    return router
