"""A readable record of everything NOVA does on its own.

Two files in the same folder: a JSON-lines file for machines and a plain-text
log the user can open and read. Every line carries the time, the action, the
target, the decision and the route that made it (policy, spoken, dialog, auto).

Secrets never reach the log: anything that looks like a key, token, password or
bearer value is replaced before it is written.
"""
from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional

MAX_BYTES = 1_000_000

_SECRET_PATTERNS = (
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"), "[redacted-key]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{8,}"), "[redacted-token]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{8,}"), "[redacted-token]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}"), "[redacted-key]"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-]{8,}"), r"\1 [redacted]"),
    (re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)"
                r"\s*[:=]\s*\S+"), r"\1=[redacted]"),
    (re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b"), "[redacted-blob]"),
)


def redact(value: Any) -> str:
    """Mask anything that looks like a credential, and any key NOVA has seen."""
    text = str(value if value is not None else "")
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    try:
        from app.core import secret_guard

        text = secret_guard.scrub(text)
    except Exception:                                          # noqa: BLE001
        pass
    return text


@dataclass(frozen=True)
class AuditEntry:
    action: str
    target: str = ""
    decision: str = "allow"          # allow | confirm | deny | stopped
    route: str = "policy"            # policy | spoken | dialog | auto
    detail: str = ""
    ok: bool = True

    def as_record(self, when: datetime) -> dict[str, Any]:
        return {
            "time": when.isoformat(timespec="seconds"),
            "action": redact(self.action)[:120],
            "target": redact(self.target)[:300],
            "decision": self.decision,
            "route": self.route,
            "ok": bool(self.ok),
            "detail": redact(self.detail)[:500],
        }

    def as_line(self, when: datetime) -> str:
        verdict = "OK  " if self.ok else "FAIL"
        target = f" -> {redact(self.target)[:200]}" if self.target else ""
        detail = f" ({redact(self.detail)[:160]})" if self.detail else ""
        return (f"{when.strftime('%Y-%m-%d %H:%M:%S')}  {verdict}  "
                f"{redact(self.action)[:80]}{target}  {self.decision}"
                f"[{self.route}]{detail}")


class AuditLog:
    """Append-only, thread-safe, rotating, readable."""

    def __init__(self, directory: str | os.PathLike[str], name: str = "actions") -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.json_path = self.directory / f"{name}.jsonl"
        self.text_path = self.directory / f"{name}.log"
        self._lock = threading.Lock()
        self._cache: list[dict[str, Any]] = []

    # -- writing -----------------------------------------------------------
    def record(self, action: str, target: str = "", decision: str = "allow",
               route: str = "policy", detail: str = "", ok: bool = True,
               when: Optional[datetime] = None) -> AuditEntry:
        entry = AuditEntry(action=action, target=target, decision=decision,
                           route=route, detail=detail, ok=ok)
        stamp = when or datetime.now()
        with self._lock:
            self._rotate_if_needed()
            record = entry.as_record(stamp)
            with self.json_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            with self.text_path.open("a", encoding="utf-8") as handle:
                handle.write(entry.as_line(stamp) + "\n")
            self._cache.append(record)
            del self._cache[:-200]
        return entry

    def record_many(self, entries: Iterable[AuditEntry]) -> None:
        for entry in entries:
            self.record(entry.action, entry.target, entry.decision, entry.route,
                        entry.detail, entry.ok)

    def _rotate_if_needed(self) -> None:
        try:
            if self.text_path.exists() and self.text_path.stat().st_size > MAX_BYTES:
                for path in (self.json_path, self.text_path):
                    backup = path.with_suffix(path.suffix + ".1")
                    if backup.exists():
                        backup.unlink()
                    path.rename(backup)
        except OSError:
            pass

    # -- reading -----------------------------------------------------------
    def tail(self, lines: int = 100) -> list[str]:
        try:
            with self.text_path.open("r", encoding="utf-8", errors="replace") as handle:
                content = handle.readlines()
            return [line.rstrip("\n") for line in content[-max(1, lines):]]
        except OSError:
            return []

    def recent(self, count: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._cache[-max(1, count):])

    @property
    def path(self) -> Path:
        return self.text_path


def default_audit_dir() -> Path:
    """Where the log lives: the app data folder, or a local fallback."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_STATE_HOME")
    if base:
        return Path(base) / "NOVA" / "audit"
    return Path.home() / ".nova" / "audit"
