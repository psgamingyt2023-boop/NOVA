"""NOVA starting a turn on its own, with a reason it can show and nothing invented.

He asked for a layer that notices something and offers once, or follows up on
something he said he would do. The rules that keep that from being noise:

  - every offer has evidence he can check: the file's own name and time, or the
    sentence he said, quoted back to him.
  - an offer is keyed, and a key is offered once. It is never repeated, so there
    is no nagging about the same thing twice.
  - nothing is inferred about how he feels, and no fact is invented: if there is
    no file and no sentence, there is no offer.
  - every offer that is made is written to the audit log before it is shown, so
    the list of things NOVA said first is a file he can read.

Two sources, both local:
  - a promise: "remind me to X", "I'll X tomorrow", "I will X by Friday".
  - a file: something new in a folder he pointed NOVA at.
A calendar source is only consulted when a calendar is actually connected; with
none connected it stays silent rather than guessing at his day.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Optional

# How many offers a day, and how far apart. Care, not chatter.
DAILY_LIMIT = 2
MIN_GAP = timedelta(minutes=90)

WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}

REMIND = re.compile(r"\bremind me (?:to|about|that)\s+(.{3,140})", re.IGNORECASE)
PROMISE = re.compile(
    r"\bI(?:'ll| will| am going to| need to| have to)\s+(.{3,140})", re.IGNORECASE)
WHEN_WORD = re.compile(r"\b(today|tonight|tomorrow|this evening|this morning)\b",
                       re.IGNORECASE)
WHEN_DAY = re.compile(r"\b(?:by|on|before)\s+(monday|tuesday|wednesday|thursday|friday|"
                      r"saturday|sunday)\b", re.IGNORECASE)

FILE_KINDS = (".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".csv")


@dataclass(frozen=True)
class Offer:
    key: str
    kind: str            # promise | file | calendar
    text: str            # what NOVA says, first person, short
    evidence: str        # the file name and time, or his own sentence


def _due(text: str, now: datetime) -> Optional[datetime]:
    """When a sentence becomes due, from the words in it. None when it says nothing."""
    lower = text.casefold()
    if "tonight" in lower or "this evening" in lower:
        return now.replace(hour=19, minute=0, second=0, microsecond=0)
    if "tomorrow" in lower:
        return (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    if "today" in lower or "this morning" in lower:
        return now + timedelta(hours=2)
    match = WHEN_DAY.search(lower)
    if match:
        target = WEEKDAYS[match.group(1)]
        ahead = (target - now.weekday()) % 7 or 7
        return (now + timedelta(days=ahead)).replace(hour=9, minute=0, second=0,
                                                    microsecond=0)
    return None


def extract_promises(message: str, now: Optional[datetime] = None) -> list[tuple[str, datetime]]:
    """Sentences where he said he would do something, with the time he gave it.

    Only what he actually said, and only when he named a time. A sentence with no
    time is not a promise NOVA can keep track of, so it is left alone.
    """
    now = now or datetime.now()
    found = []
    for line in re.split(r"(?<=[.!?\n])\s+", str(message or "")):
        sentence = line.strip()
        if not sentence:
            continue
        match = REMIND.search(sentence) or PROMISE.search(sentence)
        if not match:
            continue
        due = _due(sentence, now)
        if due is None:
            continue
        found.append((sentence[:200], due))
    return found


class CarePlan:
    """One sqlite table of offers, so a key is never offered twice."""

    def __init__(self, path, clock=None):
        self.path = Path(path)
        self._clock = clock or datetime.now
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path))
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS offers ("
            "key TEXT PRIMARY KEY, kind TEXT, text TEXT, evidence TEXT, "
            "created_at TEXT, offered_at TEXT, done_at TEXT)")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS promises ("
            "key TEXT PRIMARY KEY, sentence TEXT, due_at TEXT, created_at TEXT, "
            "offered_at TEXT, done_at TEXT)")
        self._db.commit()

    # -- recording what he said -------------------------------------------
    def remember(self, message: str, now: Optional[datetime] = None) -> int:
        now = now or self._clock()
        added = 0
        for sentence, due in extract_promises(message, now):
            key = "promise:" + str(abs(hash(sentence.casefold())))[:16]
            try:
                self._db.execute(
                    "INSERT OR IGNORE INTO promises (key, sentence, due_at, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (key, sentence, due.isoformat(timespec="seconds"),
                     now.isoformat(timespec="seconds")))
                added += 1
            except sqlite3.Error:
                continue
        self._db.commit()
        return added

    # -- deciding what to say ---------------------------------------------
    def next_offer(self, now: Optional[datetime] = None,
                   folder: Optional[str | Path] = None) -> Optional[Offer]:
        now = now or self._clock()
        if self._over_daily_limit(now):
            return None
        offer = self._due_promise(now) or self._new_file(folder, now)
        if offer is None:
            return None
        self._mark_offered(offer, now)
        return offer

    def _over_daily_limit(self, now: datetime) -> bool:
        day = now.date().isoformat()
        row = self._db.execute(
            "SELECT offered_at FROM offers WHERE offered_at LIKE ? ORDER BY offered_at",
            (day + "%",)).fetchall()
        if len(row) >= DAILY_LIMIT:
            return True
        if row:
            try:
                last = datetime.fromisoformat(row[-1][0])
            except ValueError:
                return False
            if now - last < MIN_GAP:
                return True
        return False

    def _due_promise(self, now: datetime) -> Optional[Offer]:
        rows = self._db.execute(
            "SELECT key, sentence, due_at FROM promises "
            "WHERE offered_at IS NULL AND done_at IS NULL AND due_at <= ? "
            "ORDER BY due_at LIMIT 1",
            (now.isoformat(timespec="seconds"),)).fetchall()
        if not rows:
            return None
        key, sentence, _due_at = rows[0]
        return Offer(
            key=str(key), kind="promise",
            text=("Sir, earlier you said: \"" + sentence.strip()
                  + "\" Do you want me to help with it now, or drop it?"),
            evidence=sentence.strip())

    def _new_file(self, folder: Optional[str | Path], now: datetime) -> Optional[Offer]:
        if not folder:
            return None
        try:
            root = Path(folder)
            if not root.is_dir():
                return None
            candidates = []
            for path in root.iterdir():
                if not path.is_file() or path.suffix.casefold() not in FILE_KINDS:
                    continue
                try:
                    changed = datetime.fromtimestamp(path.stat().st_mtime)
                except OSError:
                    continue
                if now - changed > timedelta(days=3):
                    continue
                key = "file:" + path.name + ":" + changed.strftime("%Y%m%d%H%M")
                seen = self._db.execute(
                    "SELECT 1 FROM offers WHERE key = ?", (key,)).fetchone()
                if seen:
                    continue
                candidates.append((changed, path, key))
            if not candidates:
                return None
            changed, path, key = sorted(candidates)[-1]
            return Offer(
                key=key, kind="file",
                text=("Sir, " + path.name + " was saved in " + root.name + " at "
                      + changed.strftime("%H:%M") + " today. Want me to read it?"),
                evidence=str(path) + " · " + changed.isoformat(timespec="minutes"))
        except OSError:
            return None

    def _mark_offered(self, offer: Offer, now: datetime) -> None:
        stamp = now.isoformat(timespec="seconds")
        try:
            self._db.execute(
                "INSERT OR REPLACE INTO offers (key, kind, text, evidence, created_at, "
                "offered_at) VALUES (?, ?, ?, ?, ?, ?)",
                (offer.key, offer.kind, offer.text, offer.evidence, stamp, stamp))
            self._db.execute("UPDATE promises SET offered_at = ? WHERE key = ?",
                             (stamp, offer.key))
            self._db.commit()
        except sqlite3.Error:
            pass

    # -- what he can read --------------------------------------------------
    def offered(self, limit: int = 50) -> list[dict]:
        rows = self._db.execute(
            "SELECT kind, evidence, offered_at, done_at FROM offers "
            "ORDER BY offered_at DESC LIMIT ?", (max(1, limit),)).fetchall()
        return [{"kind": row[0], "evidence": row[1], "offered_at": row[2],
                 "done": bool(row[3])} for row in rows]

    def open_promises(self) -> list[dict]:
        rows = self._db.execute(
            "SELECT sentence, due_at, offered_at FROM promises "
            "WHERE done_at IS NULL ORDER BY due_at").fetchall()
        return [{"sentence": row[0], "due_at": row[1], "offered": bool(row[2])}
                for row in rows]

    def close(self) -> None:
        try:
            self._db.close()
        except sqlite3.Error:
            pass
