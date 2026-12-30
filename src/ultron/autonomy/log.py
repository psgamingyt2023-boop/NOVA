"""The action log, and the only way an unattended action is allowed to touch a file.

Every rule here comes from docs/AUTONOMY_FLOOR.md:

* An action is only real once it is in the log. The log entry carries the exact
  path, address or app name - never a paraphrase, never "some documents".
* Undo restores what was there. A write over an existing file keeps a copy of
  the old bytes first; a write that creates a file deletes it again on undo.
* The log, its backups and the autonomy settings directory are out of reach of
  undo and of every write this module performs. An unattended action therefore
  cannot rewrite its own record or its own settings.
* A read cannot be undone, and the entry says so instead of pretending.

The three methods that touch a file are private on purpose. The only public way
in is ultron.autonomy.actions.AutonomyActions, which checks the switch, the mode,
the folder scope, the credentials rule and the approval card before it calls
them. Nothing else in NOVA should call these; a call here skips the floor.

The file is append-only JSON Lines. An undo never edits or deletes the original
row; it appends a second row that points at it, so the history keeps both what
happened and that it was taken back.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Iterable

ENTRY = "action"

#: The one part of NOVA's own folder an unattended action may write to.
SCRATCH_DIR_NAME = "scratch"
#: Files that are never writable, wherever they sit.
PROTECTED_NAMES = {"settings.json", "actions.jsonl", "approvals.jsonl"}
UNDO = "undo"

#: Action kinds. A read is the only one that can never be taken back, because
#: nothing was changed to change back.
KINDS = ("read", "write", "delete", "open", "outward", "screen")


class ActionLogError(Exception):
    """The log refused the action, or could not record it."""


class UndoRefused(ActionLogError):
    """This action cannot be undone, and the log says why."""


def default_base_dir() -> Path:
    """Where the log lives. Override with NOVA_AUTONOMY_DIR (used by tests)."""
    override = os.environ.get("NOVA_AUTONOMY_DIR", "").strip()
    if override:
        return Path(override)
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(root) / "NOVA" / "autonomy"
    return Path.home() / ".nova" / "autonomy"


class ActionLog:
    """Append-only record of what NOVA did on its own, with undo for what can be undone."""

    def __init__(self, base_dir: str | os.PathLike[str] | None = None) -> None:
        self.base = Path(base_dir) if base_dir is not None else default_base_dir()
        self.base.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.base, 0o700)
        except OSError:
            pass  # Windows and odd filesystems: not fatal, the folder is per-user anyway.
        self.path = self.base / "actions.jsonl"
        self.backups = self.base / "backups"
        self.backups.mkdir(exist_ok=True)
        #: The row most recently appended, so a caller that only wants the text
        #: of a read can still get the entry's id for the undo question.
        self.last_entry: dict[str, Any] | None = None

    # ------------------------------------------------------------------ guards

    def _guard_writable(self, path: Path) -> Path:
        """Refuse anything inside NOVA's own autonomy folder.

        This is the teeth behind "autonomy must not be able to write to its own
        settings file": the settings, the log and the backups all live under
        ``self.base``, and no method here will write inside it for an action.
        """
        target = Path(path).expanduser()
        try:
            resolved = target.resolve()
        except OSError as exc:  # pragma: no cover - unreadable parent
            raise ActionLogError(f"cannot resolve {target}: {exc}") from exc
        base = self.base.resolve()
        if resolved == base or base in resolved.parents:
            # NOVA's own folder is off limits, with one exception: its scratch
            # folder, which is where AUTONOMY_FLOOR.md §5 says unattended writes
            # go. The settings, the log and the approval record stay refused.
            scratch = (base / SCRATCH_DIR_NAME).resolve()
            in_scratch = scratch in resolved.parents
            if not in_scratch or resolved.name in PROTECTED_NAMES:
                raise ActionLogError(
                    f"refused: {resolved} is inside NOVA's own autonomy folder, "
                    "which no unattended action may touch"
                )
        if resolved.is_dir():
            raise ActionLogError(f"refused: {resolved} is a folder, not a file")
        return resolved

    # ----------------------------------------------------------------- writing

    def _append(self, row: dict[str, Any]) -> dict[str, Any]:
        line = json.dumps(row, ensure_ascii=False)
        try:
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            raise ActionLogError(f"could not write the action log: {exc}") from exc
        return row

    def _new_id(self) -> str:
        return "act-" + uuid.uuid4().hex[:16]

    def _entry(
        self,
        kind: str,
        target: str,
        *,
        summary: str = "",
        undo: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        row: dict[str, Any] = {
            "type": ENTRY,
            "id": self._new_id(),
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "kind": kind,
            "target": target,
            "summary": summary,
            "undo": undo or {"kind": "none", "why": "nothing was changed"},
        }
        if extra:
            row.update(extra)
        self.last_entry = self._append(row)
        return self.last_entry

    # ------------------------------------------------------------ the actions

    def _read_text(self, path: str | os.PathLike[str], *, encoding: str = "utf-8") -> str:
        """Read a file, and log that it was read. A read is never undoable."""
        target = Path(path).expanduser().resolve()
        try:
            text = target.read_text(encoding=encoding)
        except OSError as exc:
            self._entry(
                "read",
                str(target),
                summary=f"failed: {exc}",
                undo={"kind": "none", "why": "a read cannot be undone"},
            )
            raise
        self._entry(
            "read",
            str(target),
            summary=f"read {len(text)} characters",
            undo={"kind": "none", "why": "a read cannot be undone"},
        )
        return text

    def _write_text(
        self,
        path: str | os.PathLike[str],
        text: str,
        *,
        encoding: str = "utf-8",
        summary: str = "",
    ) -> dict[str, Any]:
        """Write a file, keeping the old bytes so undo can put them back."""
        target = self._guard_writable(path)
        existed = target.exists()
        backup: Path | None = None
        if existed:
            backup = self.backups / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}.bak"
            backup.write_bytes(target.read_bytes())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding=encoding)
        return self._entry(
            "write",
            str(target),
            summary=summary or ("replaced the file" if existed else "created the file"),
            undo={
                "kind": "restore_file" if existed else "delete_file",
                "path": str(target),
                "backup": str(backup) if backup else "",
            },
            extra={"existed": existed},
        )

    def _delete_file(self, path: str | os.PathLike[str], *, summary: str = "") -> dict[str, Any]:
        """Delete a file, keeping its bytes so undo can put it back."""
        target = self._guard_writable(path)
        if not target.exists():
            raise ActionLogError(f"refused: {target} does not exist")
        backup = self.backups / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}.bak"
        backup.write_bytes(target.read_bytes())
        target.unlink()
        return self._entry(
            "delete",
            str(target),
            summary=summary or "deleted the file",
            undo={"kind": "restore_file", "path": str(target), "backup": str(backup)},
        )

    def record_external(
        self,
        kind: str,
        target: str,
        *,
        summary: str = "",
        why_not_undoable: str = "this happens outside a file, so there is nothing here to put back",
        refused: bool = False,
    ) -> dict[str, Any]:
        """Log something that is not a file change: opening an app, a refusal, a breach."""
        if kind not in KINDS:
            raise ActionLogError(f"unknown action kind: {kind}")
        return self._entry(
            kind,
            target,
            summary=summary,
            undo={"kind": "none", "why": why_not_undoable},
            extra={"refused": True} if refused else None,
        )

    # -------------------------------------------------------------- the record

    def rows(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        out: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # a torn line never hides the rest of the history
        return out

    def entries(self, *, limit: int | None = None) -> list[dict[str, Any]]:
        """Every action, newest first, with its undo folded in."""
        undos = {r.get("of"): r for r in self.rows() if r.get("type") == UNDO}
        actions: list[dict[str, Any]] = []
        for row in self.rows():
            if row.get("type") != ENTRY:
                continue
            merged = dict(row)
            undo_row = undos.get(row.get("id"))
            merged["undone_at"] = undo_row.get("ts") if undo_row else None
            merged["undo_outcome"] = undo_row.get("outcome") if undo_row else None
            merged["undoable"] = merged["undone_at"] is None and (row.get("undo") or {}).get("kind") != "none"
            merged["undo_note"] = (row.get("undo") or {}).get("why", "")
            actions.append(merged)
        actions.reverse()
        return actions[:limit] if limit else actions

    def get(self, action_id: str) -> dict[str, Any]:
        for entry in self.entries():
            if entry.get("id") == action_id:
                return entry
        raise ActionLogError(f"no action with id {action_id}")

    # ------------------------------------------------------------------- undo

    def undo(self, action_id: str) -> dict[str, Any]:
        """Put back what this action changed, and say so in the log."""
        entry = self.get(action_id)
        if entry.get("undone_at"):
            raise UndoRefused(f"{action_id} was already undone at {entry['undone_at']}")
        spec = entry.get("undo") or {}
        kind = spec.get("kind")
        if kind == "none":
            raise UndoRefused(spec.get("why") or "this action cannot be undone")

        if kind == "restore_file":
            target = self._guard_writable(spec["path"])
            backup = Path(spec["backup"])
            if not backup.exists():
                raise UndoRefused(f"the saved copy of {target} is gone, so it cannot be put back")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(backup.read_bytes())
            outcome = "put the previous contents back"
        elif kind == "delete_file":
            target = self._guard_writable(spec["path"])
            if not target.exists():
                outcome = "the file was already gone"
            else:
                target.unlink()
                outcome = "removed the file it created"
        else:  # pragma: no cover - a log written by a newer version
            raise UndoRefused(f"unknown undo kind: {kind}")

        return self._append(
            {
                "type": UNDO,
                "of": action_id,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "outcome": outcome,
            }
        )

    # ------------------------------------------------------------------ tidy up

    def prune_backups(self, keep_after_days: int = 7) -> int:
        """Old copies of files are not worth keeping forever.

        Seven days is the promise in AUTONOMY_FLOOR.md §11, not a guess.
        """
        cutoff = time.time() - keep_after_days * 86400
        removed = 0
        for backup in self.backups.glob("*.bak"):
            try:
                if backup.stat().st_mtime < cutoff:
                    backup.unlink()
                    removed += 1
            except OSError:
                continue
        return removed


def describe(entries: Iterable[dict[str, Any]]) -> list[str]:
    """One line per action, for a log tail in a bug report."""
    lines = []
    for entry in entries:
        state = "undone" if entry.get("undone_at") else ("undoable" if entry.get("undoable") else "not undoable")
        lines.append(f"{entry['ts']}  {entry['kind']:<6}  {entry['target']}  ({state})")
    return lines
