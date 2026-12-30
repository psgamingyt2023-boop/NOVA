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
from ultron.autonomy.pc import PcUnavailable, default_driver
from ultron.autonomy.settings import (
    AutonomySettings,
    autonomous_run,
    in_autonomous_run,
    is_credential_path,
    now_stamp,
    scratch_dir,
)

#: What NOVA can do on the screen. Each one is either asked for by him in the
#: conversation, or chosen by NOVA for itself - and the two are not the same:
#:
#:   - He named the target ("open notepad", "type this"): it runs, because his
#:     sentence is the approval, and the log records the exact target anyway.
#:   - NOVA chose the target (it decided which app to click in, what to type into
#:     something he did not name): it needs a card, every time.
#:   - Unattended: never, whichever of the two it was.
#:
#: There is no mode and no allow-list that makes any of them run by itself.
#:
#: What stays card-only even when he names it: anything that sends something
#: outward, deletes, spends, or closes an app that may have unsaved work. Those
#: are not screen actions with a named target; they go through their own methods,
#: which have no attended path at all.
PC_ACTIONS = ("open_app", "focus_window", "type_text", "press_keys", "click_at", "screenshot")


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
        #: The machine NOVA is running on. Tests pass a recording driver.
        self.driver = None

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

    # -------------------------------------------------------------- the screen

    @staticmethod
    def pc_target(kind: str, args: dict[str, Any]) -> str:
        """The exact thing a card has to name, built from the action and its arguments."""
        if kind == "open_app":
            return f"app:{str(args.get('name', '')).strip()}"
        if kind == "focus_window":
            return f"window:{str(args.get('title', '')).strip()}"
        if kind == "type_text":
            return f"type:{str(args.get('text', ''))}"
        if kind == "press_keys":
            return f"keys:{str(args.get('combo', '')).strip().lower()}"
        if kind == "click_at":
            return f"click:{int(args.get('x', -1))},{int(args.get('y', -1))}"
        if kind == "screenshot":
            return "screenshot:this screen"
        return f"{kind}:{args}"

    def _check_pc_card(
        self, kind: str, target: str, approval_id: str | None, attended: bool = False
    ) -> None:
        """Whether this screen action may run, and on whose authority.

        ``attended`` is only ever set by the caller that took the target out of his
        own message. Then his sentence is the approval and there is no card. When
        NOVA chose the target itself, ``attended`` is False and a card for exactly
        this action is required, spent by the one run, with no lookup by kind and
        target: no mode gets around it and no earlier yes is remembered.
        """
        if in_autonomous_run():
            raise self._refuse(
                kind,
                target,
                "NOVA cannot do this while it is working unattended: it needs you at the machine to allow it",
            )
        if attended:
            return
        if not approval_id:
            raise self._refuse(
                kind,
                target,
                "this needs you to allow it on a card naming exactly this action, and there is no card",
            )
        try:
            card = self.approvals.get(approval_id)
        except ActionLogError as exc:
            raise self._refuse(kind, target, "that card does not exist any more") from exc
        if card.get("kind") != kind or card.get("target") != target:
            raise self._refuse(kind, target, "that card was for a different action, and a card never carries over")
        state = self.approvals.state(card)
        if state != "allowed":
            raise self._refuse(kind, target, f"that card is {state}, so it cannot be used")
        self.approvals.consume(approval_id)

    def ask_for_pc(self, kind: str, args: dict[str, Any], *, summary: str = "", reason: str = "") -> dict[str, Any]:
        """Put a card in front of him for one screen action, with its arguments on it."""
        if kind not in PC_ACTIONS:
            raise self._refuse(kind, str(args)[:120], "no such action on this PC")
        target = self.pc_target(kind, args)
        if target.endswith(":") or target.endswith(":-1,-1"):
            raise self._refuse(kind, target, "the card has to name what it would do")
        return self.approvals.ask(kind, target, summary=summary, reason=reason, args=args)

    def pc_action(
        self,
        kind: str,
        args: dict[str, Any],
        *,
        approval_id: str | None = None,
        attended: bool = False,
    ) -> dict[str, Any]:
        """Do one screen action: on his sentence when he named it, else on a card."""
        if kind not in PC_ACTIONS:
            raise self._refuse(kind, str(args)[:120], "no such action on this PC")
        target = self.pc_target(kind, args)
        # Deliberately no master-switch check here. The switch exists to stop NOVA
        # working on its own; a screen action only ever happens because he pressed
        # allow on a card naming it, and that press is the authority. The switch
        # still keeps it out of every unattended run, through in_autonomous_run().
        self._check_pc_card(kind, target, approval_id, attended)
        driver = self.driver or default_driver()
        try:
            if kind == "screenshot":
                folder = self.scratch / "screens"
                detail = driver.screenshot(folder / f"{now_stamp().replace(':', '')}-screen.png")
            elif kind == "open_app":
                detail = driver.open_app(str(args.get("name", "")))
            elif kind == "focus_window":
                detail = driver.focus_window(str(args.get("title", "")))
            elif kind == "type_text":
                detail = driver.type_text(str(args.get("text", "")))
            elif kind == "press_keys":
                detail = driver.press_keys(str(args.get("combo", "")))
            else:
                detail = driver.click_at(int(args.get("x", -1)), int(args.get("y", -1)))
        except PcUnavailable as exc:
            self.log.record_external(
                "screen",
                target,
                summary=f"could not: {exc}",
                why_not_undoable=str(exc),
                refused=True,
            )
            raise Refused(str(exc)) from exc
        self.log.record_external(
            "screen",
            target,
            summary=detail,
            why_not_undoable="what NOVA did on the screen cannot be undone",
        )
        return {"done": True, "detail": detail, "target": target}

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
