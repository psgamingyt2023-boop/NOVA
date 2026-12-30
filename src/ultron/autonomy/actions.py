"""The one door to an unattended action, and the floor checked inside it.

Every rule in docs/AUTONOMY_FLOOR.md that can be checked at the moment of an
action is checked here, in the same function that writes the log entry. There is
deliberately no second route: the scheduler, the tray, a future chat command and
a test script all call these three methods, and each one refuses before it
touches the disk.

What is checked, in order, on every call:

1. The master switch is on. Off means off: nothing reads, nothing writes.
2. Mode. "Ask first" needs an approved card for the exact action, reads
   included. "Allowed work only" lets reads inside the named folders run, and
   still needs a card for a write into a named folder.
3. The path is inside a folder he named, and not a credentials path (§3).
4. A write outside the scratch folder needs an approved card naming that exact
   path (§5).
5. The action is written to the log, and refusals are written too, so a blocked
   attempt is visible rather than silent.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ultron.autonomy.approvals import ApprovalStore
from ultron.autonomy.log import ActionLog, ActionLogError
from ultron.autonomy.settings import (
    AutonomySettings,
    autonomous_run,
    is_credential_path,
    scratch_dir,
)


class Refused(ActionLogError):
    """The floor said no. The message is written for him to read, not for a stack trace."""


class AutonomyActions:
    """Read, write and delete, with the whole floor enforced at the door."""

    def __init__(
        self,
        base_dir: str | os.PathLike[str] | None = None,
        *,
        log: ActionLog | None = None,
        settings: AutonomySettings | None = None,
        approvals: ApprovalStore | None = None,
    ) -> None:
        self.base = Path(base_dir) if base_dir is not None else None
        self.settings = settings or AutonomySettings(base_dir)
        self.log = log or ActionLog(self.settings.base)
        self.approvals = approvals or ApprovalStore(self.settings.base)
        self.scratch = scratch_dir(self.settings.base)

    # ------------------------------------------------------------------ helpers

    def _refuse(self, kind: str, target: str, reason: str) -> "Refused":
        """Record the refusal, then raise. A blocked attempt is never silent."""
        try:
            self.log.record_external(
                kind,
                target,
                summary=f"refused: {reason}",
                why_not_undoable=reason,
                refused=True,
            )
        except ActionLogError:
            pass  # the refusal still stands even if the log itself is unwritable
        return Refused(reason)

    def _resolve(self, path: str | os.PathLike[str]) -> Path:
        return Path(str(path)).expanduser().resolve()

    def _inside(self, target: Path, folder: Path) -> bool:
        return target == folder or folder in target.parents

    def _check_enabled(self, kind: str, target: str) -> None:
        if not self.settings.enabled:
            raise self._refuse(kind, target, "the autonomy switch is off")

    def _check_scope(self, kind: str, target: Path) -> None:
        if is_credential_path(target):
            raise self._refuse(kind, str(target), "that is a credentials file, which is never read or written unattended")
        folders = self.settings.folders()
        if not any(self._inside(target, folder) for folder in folders):
            named = ", ".join(folder.name for folder in folders) or "no folders"
            raise self._refuse(kind, str(target), f"that path is outside the folders he named ({named})")

    def _check_approval(self, kind: str, target: Path, approval_id: str | None) -> None:
        """A write, or any action in ask-first mode, needs a card naming this thing."""
        card = None
        if approval_id:
            try:
                card = self.approvals.get(approval_id)
            except ActionLogError:
                card = None
            if card and (card.get("kind") != kind or card.get("target") != str(target)):
                card = None  # never carries over to a different action
            if card and self.approvals.state(card) != "allowed":
                card = None
        if card is None:
            card = self.approvals.allowed_for(kind, str(target))
        if card is None:
            raise self._refuse(kind, str(target), "this needs his approval on a card naming this exact path, and there is none")
        self.approvals.consume(card["id"])

    # ------------------------------------------------------------------ actions

    def read_text(self, path: str | os.PathLike[str], *, encoding: str = "utf-8", approval_id: str | None = None) -> str:
        target = self._resolve(path)
        self._check_enabled("read", str(target))
        self._check_scope("read", target)
        if self.settings.mode == "ask":
            self._check_approval("read", target, approval_id)
        with autonomous_run():
            return self.log._read_text(target, encoding=encoding)

    def list_folder(
        self,
        path: str | os.PathLike[str],
        *,
        limit: int = 200,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        """List one folder inside the named folders, never showing a secret.

        A listing is a read: it is gated the same way, it is logged the same way,
        and credentials are left out of the names as well as out of the contents.
        """
        target = self._resolve(path)
        self._check_enabled("read", str(target))
        self._check_scope("read", target)
        if self.settings.mode == "ask":
            self._check_approval("read", target, approval_id)
        if not target.is_dir():
            raise self._refuse("read", str(target), "that is not a folder")

        entries: list[dict[str, Any]] = []
        skipped = 0
        with autonomous_run():
            try:
                children = sorted(target.iterdir(), key=lambda child: (not child.is_dir(), child.name.lower()))
            except OSError as exc:
                raise self._refuse("read", str(target), f"could not read that folder: {exc}") from exc
            for child in children:
                if is_credential_path(child):
                    skipped += 1
                    continue
                if len(entries) >= limit:
                    break
                try:
                    size = child.stat().st_size if child.is_file() else None
                except OSError:
                    size = None
                entries.append({"name": child.name, "is_dir": child.is_dir(), "size": size})
            self.log.record_external(
                "read",
                str(target),
                summary=f"listed {len(entries)} entries" + (f", left out {skipped} credentials" if skipped else ""),
                why_not_undoable="a read cannot be undone",
            )
        return {"path": str(target), "entries": entries, "skipped_credentials": skipped}

    def write_text(
        self,
        path: str | os.PathLike[str],
        text: str,
        *,
        encoding: str = "utf-8",
        summary: str = "",
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        target = self._resolve(path)
        self._check_enabled("write", str(target))
        in_scratch = self._inside(target, self.scratch.resolve())
        if not in_scratch:
            # §5: a write into a folder he named needs the card, in every mode.
            self._check_scope("write", target)
            self._check_approval("write", target, approval_id)
        with autonomous_run():
            return self.log._write_text(target, text, encoding=encoding, summary=summary)

    def delete_file(self, path: str | os.PathLike[str], *, summary: str = "", approval_id: str | None = None) -> dict[str, Any]:
        target = self._resolve(path)
        self._check_enabled("delete", str(target))
        in_scratch = self._inside(target, self.scratch.resolve())
        if not in_scratch:
            self._check_scope("delete", target)
            self._check_approval("delete", target, approval_id)
        with autonomous_run():
            return self.log._delete_file(target, summary=summary)

    # ------------------------------------------------------------------ asking

    def ask_for_write(self, path: str | os.PathLike[str], *, summary: str = "", reason: str = "") -> dict[str, Any]:
        """Put the exact path on a card. This is the only way a write outside scratch is approved."""
        target = self._resolve(path)
        if not self.settings.enabled:
            raise self._refuse("write", str(target), "the autonomy switch is off")
        self._check_scope("write", target)
        return self.approvals.ask("write", str(target), summary=summary, reason=reason)
