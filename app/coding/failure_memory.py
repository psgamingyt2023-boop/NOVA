"""What already failed here, so the same attempt is not made twice.

A coding run that fails leaves a lesson: this edit on this file broke the import,
that command needed a different interpreter, this test only passes when the
fixture is rebuilt. Keeping those lessons per repo is the difference between a
tool that learns and one that walks into the same wall every session.

Stored in `.nova/failures.json` inside the project, capped, deduplicated by
signature, and readable by the user. It records failures only: never code, never
a secret, never anything from outside the project.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Sequence

STORE_DIR = ".nova"
STORE_FILE = "failures.json"
MAX_ENTRIES = 200
REPEAT_LIMIT = 2          # the same approach failing twice is a pattern, not bad luck


def _signature(file: str, action: str, reason: str) -> str:
    """A stable fingerprint of what failed, ignoring line numbers and addresses."""
    cleaned = re.sub(r":\d+", "", str(reason))
    cleaned = re.sub(r"\b0x[0-9a-f]+\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = " ".join(cleaned.split()).casefold()[:300]
    raw = "|".join([str(file), str(action), cleaned])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


@dataclass
class Lesson:
    signature: str
    file: str
    action: str
    reason: str
    count: int = 1
    first_seen: float = 0.0
    last_seen: float = 0.0
    symbol: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "signature": self.signature, "file": self.file, "action": self.action,
            "reason": self.reason, "count": self.count, "symbol": self.symbol,
            "first_seen": self.first_seen, "last_seen": self.last_seen,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Lesson":
        return cls(
            signature=str(data.get("signature", "")),
            file=str(data.get("file", "")),
            action=str(data.get("action", "")),
            reason=str(data.get("reason", "")),
            count=int(data.get("count", 1) or 1),
            first_seen=float(data.get("first_seen", 0.0) or 0.0),
            last_seen=float(data.get("last_seen", 0.0) or 0.0),
            symbol=str(data.get("symbol", "")),
        )


class FailureMemory:
    """Per-repo lessons, kept in the project and safe to delete at any time."""

    def __init__(self, repo: str | Path):
        self.repo = Path(repo)
        self.path = self.repo / STORE_DIR / STORE_FILE
        self.lessons: Dict[str, Lesson] = {}
        self._load()

    # -- storage -----------------------------------------------------------
    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for item in data.get("lessons", []):
            try:
                lesson = Lesson.from_dict(item)
            except (TypeError, ValueError):
                continue
            if lesson.signature:
                self.lessons[lesson.signature] = lesson

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            ordered = sorted(self.lessons.values(), key=lambda item: item.last_seen, reverse=True)
            self.path.write_text(json.dumps({
                "version": 1,
                "repo": str(self.repo),
                "lessons": [lesson.as_dict() for lesson in ordered[:MAX_ENTRIES]],
            }, indent=2), encoding="utf-8")
        except OSError:
            pass

    # -- recording ---------------------------------------------------------
    def record(self, file: str, action: str, reason: str, symbol: str = "") -> Lesson:
        signature = _signature(file, action, reason)
        now = time.time()
        lesson = self.lessons.get(signature)
        if lesson is None:
            lesson = Lesson(signature, str(file), str(action),
                            " ".join(str(reason).split())[:400],
                            count=1, first_seen=now, last_seen=now, symbol=symbol)
            self.lessons[signature] = lesson
        else:
            lesson.count += 1
            lesson.last_seen = now
            lesson.reason = " ".join(str(reason).split())[:400]
        self.save()
        return lesson

    # -- reading -----------------------------------------------------------
    def for_files(self, files: Sequence[str]) -> List[Lesson]:
        wanted = {str(item) for item in files}
        return [lesson for lesson in self.lessons.values() if lesson.file in wanted]

    def repeats(self, file: str, action: str, reason: str) -> int:
        lesson = self.lessons.get(_signature(file, action, reason))
        return lesson.count if lesson else 0

    def is_repeat(self, file: str, action: str, reason: str) -> bool:
        """True when this exact approach already failed more than once."""
        return self.repeats(file, action, reason) >= REPEAT_LIMIT

    def advice(self, files: Sequence[str] = (), budget: int = 900) -> str:
        """A short block for the planner: what went wrong here before."""
        candidates = self.for_files(files) if files else list(self.lessons.values())
        candidates = [lesson for lesson in candidates if lesson.reason]
        if not candidates:
            return ""
        candidates.sort(key=lambda lesson: (lesson.count, lesson.last_seen), reverse=True)
        lines = ["This project has already refused these attempts. Do not repeat them:"]
        for lesson in candidates[:6]:
            times = "twice" if lesson.count == 2 else "%d times" % lesson.count
            lines.append("- %s on %s failed %s: %s"
                         % (lesson.action or "edit", lesson.file, times, lesson.reason[:160]))
        return "\n".join(lines)[:budget]

    def clear(self) -> int:
        count = len(self.lessons)
        self.lessons = {}
        try:
            self.path.unlink()
        except OSError:
            pass
        return count
