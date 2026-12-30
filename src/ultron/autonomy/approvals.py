"""The approval card's other half: what NOVA is asking, and what he answered.

AUTONOMY_FLOOR.md §7: the card names the exact path, URL, app or address, an
approval expires in ten minutes, and it never carries over to a different
action. All three are enforced here, not in the screen that draws the card.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

from ultron.autonomy.log import ActionLogError, default_base_dir
from ultron.autonomy.settings import now_stamp

ASK = "ask"
DECISION = "decision"
USED = "used"

EXPIRY_SECONDS = 600  # ten minutes, from §7

DECISIONS = ("allow", "deny")


def _stamp(offset: float = 0.0) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() + offset))


class ApprovalStore:
    """Pending asks, answers, and single use. Append-only, like the action log."""

    def __init__(self, base_dir: str | os.PathLike[str] | None = None) -> None:
        self.base = Path(base_dir) if base_dir is not None else default_base_dir()
        self.base.mkdir(parents=True, exist_ok=True)
        self.path = self.base / "approvals.jsonl"

    # ------------------------------------------------------------------ writing

    def _append(self, row: dict[str, Any]) -> dict[str, Any]:
        try:
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            raise ActionLogError(f"could not write the approval file: {exc}") from exc
        return row

    def ask(
        self,
        kind: str,
        target: str,
        *,
        summary: str = "",
        reason: str = "",
        args: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Put a card in front of him. The target is the exact thing, never a summary."""
        if not target.strip():
            raise ActionLogError("refused: an approval has to name the exact path, address or app")
        row = {
            "type": ASK,
            "id": "appr-" + uuid.uuid4().hex[:16],
            "ts": now_stamp(),
            "expires_at": _stamp(EXPIRY_SECONDS),
            "kind": kind,
            "target": target,
            "summary": summary,
            "reason": reason,
        }
        if args is not None:
            # A screen action carries what it would do, so allowing the card can run
            # exactly that and nothing else.
            row["args"] = args
        return self._append(row)

    def decide(self, approval_id: str, decision: str) -> dict[str, Any]:
        """His answer: allow or deny. Anything else is refused."""
        if decision not in DECISIONS:
            raise ActionLogError(f"unknown decision: {decision}")
        card = self.get(approval_id)
        state = self.state(card)
        if state == "expired":
            raise ActionLogError("that card has expired; it has to be asked again")
        if state != "pending":
            raise ActionLogError(f"that card was already answered ({state})")
        return self._append({"type": DECISION, "id": approval_id, "ts": now_stamp(), "decision": decision})

    def consume(self, approval_id: str) -> dict[str, Any]:
        """An approval is good for one action, not for every action like it."""
        card = self.get(approval_id)
        if self.state(card) != "allowed":
            raise ActionLogError("that approval is not usable")
        return self._append({"type": USED, "id": approval_id, "ts": now_stamp()})

    # ------------------------------------------------------------------ reading

    def rows(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out

    def _folded(self) -> list[dict[str, Any]]:
        cards: dict[str, dict[str, Any]] = {}
        for row in self.rows():
            if row.get("type") == ASK:
                cards[row["id"]] = dict(row, decision=None, used_at=None)
            elif row.get("type") == DECISION and row.get("id") in cards:
                cards[row["id"]]["decision"] = row.get("decision")
            elif row.get("type") == USED and row.get("id") in cards:
                cards[row["id"]]["used_at"] = row.get("ts")
        return list(cards.values())

    def state(self, card: dict[str, Any]) -> str:
        if card.get("used_at"):
            return "used"
        if card.get("decision") == "deny":
            return "denied"
        if _expired(card.get("expires_at", "")):
            return "expired"
        if card.get("decision") == "allow":
            return "allowed"
        return "pending"

    def get(self, approval_id: str) -> dict[str, Any]:
        for card in self._folded():
            if card["id"] == approval_id:
                return card
        raise ActionLogError(f"no approval with id {approval_id}")

    def pending(self) -> list[dict[str, Any]]:
        """Unanswered, unexpired cards, oldest first, with the time left on each."""
        out = []
        for card in self._folded():
            if self.state(card) != "pending":
                continue
            out.append(dict(card, seconds_left=_seconds_left(card.get("expires_at", ""))))
        out.sort(key=lambda c: c["ts"])
        return out

    def allowed_for(self, kind: str, target: str) -> dict[str, Any] | None:
        """An approval for exactly this action, still inside its ten minutes."""
        for card in self._folded():
            if card.get("kind") != kind or card.get("target") != target:
                continue
            if self.state(card) == "allowed":
                return card
        return None


def _parse(stamp: str) -> float | None:
    for fmt in ("%Y-%m-%dT%H:%M:%S%z",):
        try:
            return time.mktime(time.strptime(stamp, fmt))
        except (ValueError, TypeError):
            continue
    return None


def _expired(stamp: str) -> bool:
    when = _parse(stamp)
    if when is None:
        return True  # an unreadable expiry is not an approval
    return time.time() > when


def _seconds_left(stamp: str) -> int:
    when = _parse(stamp)
    if when is None:
        return 0
    return max(0, int(when - time.time()))
