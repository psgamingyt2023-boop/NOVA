"""Read the action log, and undo what can be undone.

Two endpoints, both thin: the rules live in ultron.autonomy.log, so the tray,
the Settings screen and any future scheduler all go through the same code.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ultron.autonomy.log import ActionLog, ActionLogError, UndoRefused


def create_autonomy_router(log: ActionLog | None = None) -> APIRouter:
    """Build the autonomy router. Tests pass their own ActionLog."""
    router = APIRouter(prefix="/v1/autonomy", tags=["autonomy"])
    action_log = log or ActionLog()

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
