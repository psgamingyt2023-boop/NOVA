"""Undo for the steps that change something, and an honest answer when they cannot.

Every step that touches his files leaves a way back before it runs:

  * a move leaves "put it back where it came from";
  * a copy leaves "remove the copy";
  * a new folder leaves "remove the folder", and only while it is still empty.

Steps that change the screen are a different case. Typing into someone's window or
pressing a hotkey has no general inverse, so those record nothing and the run view
says plainly that the step cannot be undone, instead of offering a button that
would lie.

Undo never overwrites and never deletes something that was not created by the step
it is undoing. If the way back is blocked, it says why and changes nothing.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

MOVE_BACK = "move_back"
REMOVE = "remove"

# The tools whose effect on the disk can be reversed, and how.
UNDOABLE = {"move_file": MOVE_BACK, "copy_file": REMOVE, "make_folder": REMOVE}


class UndoError(Exception):
    """The way back is blocked, with the reason he needs to hear."""


@dataclass
class UndoRecord:
    undo_id: str
    plan_id: str
    index: int
    tool: str
    label: str
    kind: str
    payload: dict = field(default_factory=dict)
    done: bool = False
    created_at: float = field(default_factory=time.time)

    def describe(self) -> str:
        return "Step %d: %s" % (self.index + 1, self.label)


def record_for_step(plan_id: str, index: int, tool: str, args: dict) -> Optional[UndoRecord]:
    """The way back for one step, or None when there is no honest one."""
    kind = UNDOABLE.get(str(tool or ""))
    if kind is None:
        return None
    args = dict(args or {})
    if kind == MOVE_BACK:
        source = str(args.get("source", "") or "")
        destination = str(args.get("destination", "") or "")
        if not source or not destination:
            return None
        return UndoRecord(undo_id="undo-" + uuid.uuid4().hex[:10], plan_id=plan_id,
                          index=int(index), tool=tool, kind=MOVE_BACK,
                          label="move it back to " + source,
                          payload={"source": destination, "destination": source})
    path = str(args.get("path", "") or args.get("destination", "") or "")
    if not path:
        return None
    label = ("remove the new folder " + path if tool == "make_folder"
             else "remove the copy at " + path)
    return UndoRecord(undo_id="undo-" + uuid.uuid4().hex[:10], plan_id=plan_id,
                      index=int(index), tool=tool, kind=REMOVE, label=label,
                      payload={"path": path, "only_if_empty": tool == "make_folder"})


def apply_record(record: UndoRecord) -> str:
    """Carry out one way back, and say what happened. Raises when it cannot."""
    payload = dict(record.payload or {})
    if record.kind == MOVE_BACK:
        source = Path(str(payload.get("source", "")))
        destination = Path(str(payload.get("destination", "")))
        if not source.exists():
            raise UndoError("There is nothing at %s to move back." % source)
        if destination.exists():
            raise UndoError("%s is already there, so NOVA did not overwrite it."
                            % destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(destination))
        return "Moved it back to " + str(destination)
    if record.kind == REMOVE:
        path = Path(str(payload.get("path", "")))
        if not path.exists():
            raise UndoError("There is nothing at %s any more." % path)
        if path.is_dir():
            if payload.get("only_if_empty") and any(path.iterdir()):
                raise UndoError("%s is not empty now, so NOVA left it alone." % path)
            if any(path.iterdir()):
                raise UndoError("%s is not empty, so NOVA left it alone." % path)
            path.rmdir()
            return "Removed the folder " + str(path)
        path.unlink()
        return "Removed " + str(path)
    raise UndoError("NOVA does not know how to undo that step.")


class UndoStore:
    """The ways back, kept on disk so a closed window does not lose them."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path))
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS undos (undo_id TEXT PRIMARY KEY, plan_id TEXT, "
            "idx INTEGER, tool TEXT, label TEXT, kind TEXT, payload TEXT, done INTEGER, "
            "created_at REAL)")
        self._db.commit()

    def save(self, record: UndoRecord) -> UndoRecord:
        self._db.execute(
            "INSERT OR REPLACE INTO undos (undo_id, plan_id, idx, tool, label, kind, "
            "payload, done, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (record.undo_id, record.plan_id, record.index, record.tool, record.label,
             record.kind, json.dumps(record.payload), int(bool(record.done)),
             record.created_at))
        self._db.commit()
        return record

    def _row(self, row) -> UndoRecord:
        return UndoRecord(undo_id=row[0], plan_id=row[1], index=row[2], tool=row[3],
                          label=row[4], kind=row[5], payload=json.loads(row[6] or "{}"),
                          done=bool(row[7]), created_at=row[8] or 0.0)

    def for_plan(self, plan_id: str, pending_only: bool = True) -> list:
        query = ("SELECT undo_id, plan_id, idx, tool, label, kind, payload, done, "
                 "created_at FROM undos WHERE plan_id = ?")
        if pending_only:
            query += " AND done = 0"
        query += " ORDER BY idx DESC"
        return [self._row(row) for row in self._db.execute(query, (plan_id,))]

    def latest_pending(self, plan_id: str) -> Optional[UndoRecord]:
        rows = self.for_plan(plan_id, pending_only=True)
        return rows[0] if rows else None

    def mark_done(self, undo_id: str) -> None:
        self._db.execute("UPDATE undos SET done = 1 WHERE undo_id = ?", (undo_id,))
        self._db.commit()

    def recent(self, limit: int = 20) -> list:
        rows = self._db.execute(
            "SELECT undo_id, plan_id, idx, tool, label, kind, payload, done, created_at "
            "FROM undos ORDER BY created_at DESC LIMIT ?", (max(1, limit),)).fetchall()
        return [self._row(row) for row in rows]
