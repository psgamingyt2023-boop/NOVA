"""Every change NOVA makes, and how to put it back.

One record per action that changed something on this PC: a file it wrote, a file
it deleted, a setting it changed, a command it ran. Each record carries either the
means to reverse it or a plain statement that it cannot be reversed.

The rules this module follows:
- Undo says what it is about to undo before it does it.
- Undo refuses when the reversal would not be honest. Half-reversing an action is
  worse than leaving it alone, because it looks like it worked.
- A file NOVA overwrites is copied first. A file it creates is deleted on undo. A
  command that ran cannot be un-run, and the record says so instead of pretending.

The existing repairs in app/core/self_heal.py already keep a copy of what they
replace; this is the same idea for everything else, in one place the UI can ask.
"""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

MAX_CHECKPOINTS = 200


class UndoRefused(RuntimeError):
    """The reversal would not be honest, so it was not attempted."""


@dataclass
class Checkpoint:
    id: int
    at: str
    kind: str                 # file_write | file_delete | setting | command
    summary: str              # "wrote app/main.py"
    target: str
    reversible: bool
    reason: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)
    undone_at: Optional[str] = None


class CheckpointStore:
    """A small local log of changes, with what is needed to reverse each one."""

    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path).expanduser()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.backup_dir = self.database_path.parent / "checkpoint_backups"
        self._handlers: Dict[str, Callable[[Checkpoint], str]] = {}
        self._initialize()

    # -- storage ---------------------------------------------------------
    def _connect(self):
        import sqlite3

        db = sqlite3.connect(str(self.database_path), timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def _initialize(self):
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS checkpoints (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    at TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    target TEXT NOT NULL,
                    reversible INTEGER NOT NULL DEFAULT 1,
                    reason TEXT NOT NULL DEFAULT '',
                    payload TEXT NOT NULL DEFAULT '{}',
                    undone_at TEXT
                );
                CREATE INDEX IF NOT EXISTS checkpoints_recent
                    ON checkpoints(id DESC);
            """)

    def record(self, kind: str, summary: str, target: str, *,
               reversible: bool = True, reason: str = "",
               payload: Optional[Dict[str, Any]] = None) -> Checkpoint:
        at = datetime.now().isoformat(timespec="seconds")
        body = json.dumps(payload or {}, ensure_ascii=False)
        with self._connect() as db:
            cursor = db.execute(
                "INSERT INTO checkpoints(at,kind,summary,target,reversible,reason,payload) "
                "VALUES(?,?,?,?,?,?,?)",
                (at, kind, summary, str(target), 1 if reversible else 0, reason, body),
            )
            new_id = int(cursor.lastrowid)
            db.execute(
                "DELETE FROM checkpoints WHERE id <= ?",
                (new_id - MAX_CHECKPOINTS,),
            )
        return Checkpoint(new_id, at, kind, summary, str(target), reversible, reason,
                          payload or {}, None)

    def _update_payload(self, checkpoint_id: int, payload: Dict[str, Any]):
        with self._connect() as db:
            db.execute(
                "UPDATE checkpoints SET payload = ? WHERE id = ?",
                (json.dumps(payload, ensure_ascii=False), int(checkpoint_id)),
            )

    def recent(self, limit: int = 10) -> List[Checkpoint]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM checkpoints ORDER BY id DESC LIMIT ?", (max(1, int(limit)),)
            ).fetchall()
        return [self._row(row) for row in rows]

    @staticmethod
    def _row(row) -> Checkpoint:
        try:
            payload = json.loads(row["payload"] or "{}")
        except json.JSONDecodeError:
            payload = {}
        return Checkpoint(
            id=int(row["id"]), at=str(row["at"]), kind=str(row["kind"]),
            summary=str(row["summary"]), target=str(row["target"]),
            reversible=bool(row["reversible"]), reason=str(row["reason"] or ""),
            payload=payload if isinstance(payload, dict) else {},
            undone_at=row["undone_at"],
        )

    def last_undoable(self) -> Optional[Checkpoint]:
        """The newest record that has not been undone yet, reversible or not."""
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM checkpoints WHERE undone_at IS NULL ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return self._row(row) if row else None

    def get(self, checkpoint_id: int) -> Optional[Checkpoint]:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM checkpoints WHERE id = ?", (int(checkpoint_id),)
            ).fetchone()
        return self._row(row) if row else None

    def _mark_undone(self, checkpoint_id: int):
        with self._connect() as db:
            db.execute(
                "UPDATE checkpoints SET undone_at = ? WHERE id = ?",
                (datetime.now().isoformat(timespec="seconds"), int(checkpoint_id)),
            )

    # -- file helpers ----------------------------------------------------
    def _backup_path(self, checkpoint_id: int, target: Path) -> Path:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        return self.backup_dir / (str(checkpoint_id) + "-" + target.name)

    def file_write(self, target: str | Path, summary: str = ""):
        """Use around a write: the file that is there now is kept first."""
        return _FileWrite(self, Path(target), summary)

    def file_delete(self, target: str | Path, summary: str = "") -> Checkpoint:
        """Keep a copy, then delete. Returns the record to undo."""
        path = Path(target)
        checkpoint = self.record(
            "file_delete", summary or f"deleted {path.name}", str(path),
            payload={"existed": path.exists()},
        )
        if path.exists():
            backup = self._backup_path(checkpoint.id, path)
            shutil.copy2(path, backup)
            checkpoint.payload["backup"] = str(backup)
            self._update_payload(checkpoint.id, checkpoint.payload)
        return checkpoint

    def files_created(self, paths, summary: str = "") -> Checkpoint:
        """Files NOVA created where nothing was before. Undo removes them."""
        items = [str(item) for item in paths]
        return self.record(
            "files_create",
            summary or (f"created {len(items)} file" + ("" if len(items) == 1 else "s")),
            items[0] if items else "",
            payload={"paths": items},
        )

    def tree_created(self, path: str | Path, summary: str = "",
                     existed_before: bool = False) -> Checkpoint:
        """A whole directory NOVA created. Undo removes it, after saying so.

        existed_before is the caller's answer, not a fresh check: by the time this
        is recorded the folder usually exists because NOVA just made it.
        """
        target = Path(path)
        return self.record(
            "tree_create", summary or f"created the folder {target.name}", str(target),
            payload={"existed": bool(existed_before)},
        )

    def setting_changed(self, key: str, old_value: Any, new_value: Any) -> Checkpoint:
        return self.record(
            "setting", f"changed {key}", str(key),
            payload={"key": key, "old": old_value, "new": new_value},
        )

    def command_ran(self, command: str, summary: str = "") -> Checkpoint:
        return self.record(
            "command", summary or f"ran {command}", str(command),
            reversible=False,
            reason="a command that has already run cannot be un-run",
            payload={"command": str(command)},
        )

    # -- undo ------------------------------------------------------------
    def register_handler(self, kind: str, handler: Callable[[Checkpoint], str]):
        """A caller-supplied reversal, for kinds only the app can put back."""
        self._handlers[kind] = handler

    def describe(self, checkpoint: Optional[Checkpoint]) -> str:
        if checkpoint is None:
            return "There is nothing to undo."
        when = checkpoint.at.replace("T", " ")[:16]
        line = f"At {when} I {checkpoint.summary}."
        if not checkpoint.reversible:
            line += " I cannot undo that: " + (checkpoint.reason or "it cannot be reversed") + "."
        elif checkpoint.kind == "tree_create":
            line += " Undo removes that folder and everything in it."
        elif checkpoint.kind == "files_create":
            count = len(checkpoint.payload.get("paths") or [])
            line += f" Undo removes the {count} file" + ("" if count == 1 else "s") + " I created."
        elif checkpoint.kind in ("file_write", "file_delete"):
            if checkpoint.payload.get("backup"):
                line += " The copy from before it is kept, so it can be put back."
            elif not checkpoint.payload.get("existed", True):
                line += " That file did not exist before, so undo removes it."
        return line

    def undo(self, checkpoint: Optional[Checkpoint]) -> tuple[bool, str]:
        """Reverse one record. Returns (did_it, what_to_tell_him)."""
        if checkpoint is None:
            return False, "There is nothing to undo."
        checkpoint = self.get(checkpoint.id) or checkpoint
        if checkpoint.undone_at:
            return False, "That one has already been undone."
        if not checkpoint.reversible:
            return False, (
                "I cannot undo that one: "
                + (checkpoint.reason or "it cannot be reversed")
                + ". I would rather say so than half-undo it."
            )
        try:
            if checkpoint.kind == "file_write":
                message = self._undo_file_write(checkpoint)
            elif checkpoint.kind == "files_create":
                message = self._undo_files_create(checkpoint)
            elif checkpoint.kind == "tree_create":
                message = self._undo_tree_create(checkpoint)
            elif checkpoint.kind == "file_delete":
                message = self._undo_file_delete(checkpoint)
            elif checkpoint.kind in self._handlers:
                message = self._handlers[checkpoint.kind](checkpoint)
            else:
                return False, (
                    "I no longer have a way to put that back, so I have left it alone."
                )
        except UndoRefused as refusal:
            return False, str(refusal)
        except OSError as error:
            return False, f"Undo failed: {error}. Nothing was changed further."
        self._mark_undone(checkpoint.id)
        return True, message

    def _undo_file_write(self, checkpoint: Checkpoint) -> str:
        target = Path(checkpoint.target)
        backup = checkpoint.payload.get("backup")
        existed = bool(checkpoint.payload.get("existed", bool(backup)))
        if backup and Path(backup).exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(backup), target)
            return f"Put {target.name} back the way it was before I wrote it."
        if not existed:
            if target.exists():
                target.unlink()
            return f"Removed {target.name}, which I had created."
        raise UndoRefused(f"I could not find the copy of {target.name} from before, so I left it alone.")

    def _undo_files_create(self, checkpoint: Checkpoint) -> str:
        removed = 0
        for item in checkpoint.payload.get("paths") or []:
            path = Path(item)
            if path.is_file():
                path.unlink()
                removed += 1
        if not removed:
            raise UndoRefused("Those files are already gone, so there was nothing to remove.")
        return f"Removed the {removed} file" + ("" if removed == 1 else "s") + " I had created."

    def _undo_tree_create(self, checkpoint: Checkpoint) -> str:
        target = Path(checkpoint.target)
        if not target.exists():
            raise UndoRefused(f"{target.name} is already gone, so there was nothing to remove.")
        if checkpoint.payload.get("existed"):
            raise UndoRefused(
                f"{target.name} was already there before I ran, so removing it would not be "
                "an undo. I left it alone.")
        shutil.rmtree(target)
        return f"Removed the folder {target.name} and everything in it, which I had created."

    def _undo_file_delete(self, checkpoint: Checkpoint) -> str:
        target = Path(checkpoint.target)
        backup = checkpoint.payload.get("backup")
        if backup and Path(backup).exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(backup), target)
            return f"Restored {target.name}."
        raise UndoRefused(f"I could not find the copy of {target.name}, so I left it deleted.")


class _FileWrite:
    """Context manager that keeps the previous file, then lets the write happen."""

    def __init__(self, store: CheckpointStore, target: Path, summary: str):
        self.store = store
        self.target = target
        self.summary = summary or f"wrote {target.name}"
        self.checkpoint: Optional[Checkpoint] = None
        self._backup: Optional[Path] = None

    def __enter__(self):
        existed = self.target.exists()
        checkpoint = self.store.record(
            "file_write", self.summary, str(self.target),
            payload={"existed": existed},
        )
        if existed:
            backup = self.store._backup_path(checkpoint.id, self.target)
            shutil.copy2(self.target, backup)
            checkpoint.payload["backup"] = str(backup)
            self.store._update_payload(checkpoint.id, checkpoint.payload)
            self._backup = backup
        self.checkpoint = checkpoint
        return checkpoint

    def __exit__(self, exc_type, exc, traceback):
        if exc_type is None:
            return False
        # The write failed: drop the record, and the copy that went with it.
        try:
            if self._backup and self._backup.exists():
                self._backup.unlink()
            with self.store._connect() as db:
                db.execute("DELETE FROM checkpoints WHERE id = ?", (self.checkpoint.id,))
        except Exception:                                      # noqa: BLE001
            pass
        return False


_DEFAULT: Optional[CheckpointStore] = None


def set_default_store(store: Optional[CheckpointStore]):
    """The one store the app uses. Writers ask for it, they do not build one."""
    global _DEFAULT
    _DEFAULT = store


def default_store() -> Optional[CheckpointStore]:
    return _DEFAULT
