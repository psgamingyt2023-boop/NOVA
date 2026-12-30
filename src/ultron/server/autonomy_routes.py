"""Read the action log, and undo what can be undone.

Two endpoints, both thin: the rules live in ultron.autonomy.log, so the tray,
the Settings screen and any future scheduler all go through the same code.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ultron.autonomy.approvals import ApprovalStore
from ultron.autonomy.control import CONTROL
from ultron.autonomy.jobs import ReadJob
from ultron.autonomy.scheduler import Scheduler
from ultron.autonomy.log import ActionLog, ActionLogError, UndoRefused
from ultron.autonomy.selfcheck import run_gate_selfcheck
from ultron.autonomy.settings import AutonomySettings


class SettingsChange(BaseModel):
    """A change from his tray or Settings screen."""

    enabled: bool | None = None
    mode: str | None = None
    folders: list[str] | None = None


class ScheduleBody(BaseModel):
    """A schedule he adds: one folder, one interval."""

    folder: str
    every_minutes: int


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

    _scheduler_singleton: list[Scheduler] = []

    def _scheduler() -> Scheduler:
        """One scheduler per process: the timer, the screen and stop share it."""
        if _scheduler_singleton:
            return _scheduler_singleton[0]
        from ultron.autonomy.actions import AutonomyActions
        from ultron.autonomy.idle import IdleState, RunWindow

        actions = AutonomyActions(settings=settings)
        job = ReadJob(actions, RunWindow(settings, IdleState(settings.base)), control=CONTROL)
        _scheduler_singleton.append(Scheduler(job, settings.base))
        return _scheduler_singleton[0]

    @router.get("/schedules")
    def list_schedules() -> dict:
        """Every schedule he has, and what the timer is doing right now."""
        rows = [
            {
                "id": s.id,
                "folder": s.folder,
                "every_minutes": s.every_minutes,
                "enabled": s.enabled,
                "last_run": s.last_run,
            }
            for s in _scheduler().load()
        ]
        return {"count": len(rows), "schedules": rows, "state": CONTROL.state.as_dict()}

    @router.post("/schedules")
    def add_schedule(body: ScheduleBody) -> dict:
        """Only he adds these, through the screen; autonomy may not."""
        try:
            made = _scheduler().add(body.folder, body.every_minutes)
        except ActionLogError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"id": made.id, "folder": made.folder, "every_minutes": made.every_minutes}

    @router.post("/schedules/{schedule_id}/interval")
    def edit_schedule(schedule_id: str, body: ScheduleBody) -> dict:
        scheduler = _scheduler()
        rows = scheduler.load()
        for row in rows:
            if row.id == schedule_id:
                row.every_minutes = max(5, int(body.every_minutes))
                row.folder = body.folder or row.folder
        scheduler._save(rows)
        return {"ok": True}

    @router.delete("/schedules/{schedule_id}")
    def delete_schedule(schedule_id: str) -> dict:
        _scheduler().remove(schedule_id)
        return {"ok": True}

    @router.post("/stop")
    def stop_run() -> dict:
        """Halt the run in progress. Between files, never after the whole folder."""
        CONTROL.press("you pressed stop")
        return {"stopping": True, "state": CONTROL.state.as_dict()}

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
