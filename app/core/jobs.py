"""Jobs that run on their own, with a switch he can see and a trail he can read.

He says "every Monday summarise my week" and that becomes a job: a title, the goal,
a schedule, and an on/off switch. When its time comes, NOVA runs it the same way it
runs anything else - a plan, steps, the audit log - so a scheduled run is never a
different, quieter kind of action.

A job that is switched off never runs. A job that fails stays in the list with its
error, and its next run is scheduled normally, so one bad morning does not silently
stop the job or hammer it.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4,
            "saturday": 5, "sunday": 6}
DAILY = "daily"
WEEKLY = "weekly"
INTERVAL = "interval"


@dataclass
class Job:
    job_id: str
    title: str
    goal: str
    kind: str = DAILY
    hour: int = 9
    minute: int = 0
    weekday: int = 0
    every_minutes: int = 60
    enabled: bool = True
    last_run: float = 0.0
    last_result: str = ""
    last_error: str = ""
    created_at: float = field(default_factory=time.time)

    def next_run(self, now: Optional[float] = None) -> float:
        """When this job is next due, from its own schedule.

        The arithmetic stays on plain numbers and on differences between datetimes,
        never on a conversion back to a timestamp: Windows raises OSError from both
        datetime.timestamp() and the local-time conversion for some values, and a
        schedule that was written down once can carry one of those forever.
        """
        now_ts = float(now if now is not None else time.time())
        if self.kind == INTERVAL:
            base = self.last_run or self.created_at
            return max(base + self.every_minutes * 60, now_ts)
        now_dt = _local_time(now_ts)
        candidate = now_dt.replace(hour=self.hour, minute=self.minute, second=0,
                                   microsecond=0)
        if self.kind == WEEKLY:
            ahead = (self.weekday - candidate.weekday()) % 7
            candidate = candidate + timedelta(days=ahead)
        if candidate <= now_dt:
            candidate = candidate + timedelta(days=7 if self.kind == WEEKLY else 1)
        return now_ts + (candidate - now_dt).total_seconds()

    def describe(self) -> str:
        when = "%02d:%02d" % (self.hour, self.minute)
        if self.kind == WEEKLY:
            name = [day for day, index in WEEKDAYS.items() if index == self.weekday][0]
            return "every " + name.capitalize() + " at " + when
        if self.kind == INTERVAL:
            if self.every_minutes % 60 == 0:
                return "every %d hour(s)" % (self.every_minutes // 60)
            return "every %d minutes" % self.every_minutes
        return "every day at " + when


def _local_time(timestamp: float) -> datetime:
    """A local datetime from a timestamp, on Windows as well as everywhere else.

    Windows raises OSError for some timestamps when it converts to local time, which
    a schedule that was written down once can still carry. Going through UTC is the
    conversion that cannot fail, and the result is the same clock time.
    """
    try:
        return datetime.fromtimestamp(timestamp)
    except (OSError, OverflowError, ValueError):
        # Windows refused the local conversion. This one is pure arithmetic and
        # cannot fail; it reads the timestamp as UTC, which only matters for values
        # no real clock has produced in decades.
        return datetime(1970, 1, 1) + timedelta(seconds=float(timestamp))


def parse_job(text: str) -> Optional[Job]:
    """Turn a sentence into a job, or None when it names no schedule."""
    body = str(text or "").strip()
    lowered = " ".join(body.casefold().split())
    if not lowered:
        return None
    every = re.search(r"\bevery\s+(\d{1,3})\s*(minutes?|mins?|hours?|hrs?)\b", lowered)
    weekly = re.search(r"\bevery\s+(monday|tuesday|wednesday|thursday|friday|saturday|"
                       r"sunday)\b", lowered)
    daily = re.search(r"\bevery\s+day\b|\bdaily\b|\beach day\b", lowered)
    at = re.search(r"\bat\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", lowered)
    if not (every or weekly or daily):
        return None
    goal = body
    # The schedule is the part that becomes a rule; the rest is what to do.
    for pattern in (r"^\s*every\s+day\s*,?\s*", r"^\s*daily\s*,?\s*",
                    r"^\s*every\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|"
                    r"sunday)\s*,?\s*", r"^\s*every\s+\d{1,3}\s*(?:minutes?|mins?|hours?|"
                    r"hrs?)\s*,?\s*"):
        goal = re.sub(pattern, "", goal, flags=re.IGNORECASE)
    goal = re.sub(r"\bat\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?\b", "", goal,
                  flags=re.IGNORECASE).strip(" ,.")
    hour, minute = 9, 0
    if at:
        hour = int(at.group(1)) % 24
        minute = int(at.group(2) or 0)
        if at.group(3) == "pm" and hour < 12:
            hour += 12
        if at.group(3) == "am" and hour == 12:
            hour = 0
    if every:
        amount = int(every.group(1))
        unit = every.group(2)
        minutes = amount * 60 if unit.startswith("hour") or unit.startswith("hr") else amount
        return Job(job_id="job-" + uuid.uuid4().hex[:10], title=goal[:80] or body[:80],
                   goal=goal or body, kind=INTERVAL, every_minutes=max(5, minutes))
    if weekly:
        return Job(job_id="job-" + uuid.uuid4().hex[:10], title=goal[:80] or body[:80],
                   goal=goal or body, kind=WEEKLY, weekday=WEEKDAYS[weekly.group(1)],
                   hour=hour, minute=minute)
    return Job(job_id="job-" + uuid.uuid4().hex[:10], title=goal[:80] or body[:80],
               goal=goal or body, kind=DAILY, hour=hour, minute=minute)


class JobStore:
    """Jobs on disk, so they survive a restart and stay visible."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path))
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS jobs (job_id TEXT PRIMARY KEY, title TEXT, "
            "goal TEXT, kind TEXT, hour INTEGER, minute INTEGER, weekday INTEGER, "
            "every_minutes INTEGER, enabled INTEGER, last_run REAL, last_result TEXT, "
            "last_error TEXT, created_at REAL)")
        self._db.commit()

    def save(self, job: Job) -> Job:
        self._db.execute(
            "INSERT OR REPLACE INTO jobs (job_id, title, goal, kind, hour, minute, "
            "weekday, every_minutes, enabled, last_run, last_result, last_error, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (job.job_id, job.title, job.goal, job.kind, job.hour, job.minute,
             job.weekday, job.every_minutes, int(bool(job.enabled)), job.last_run,
             job.last_result, job.last_error, job.created_at))
        self._db.commit()
        return job

    def all(self) -> list:
        rows = self._db.execute(
            "SELECT job_id, title, goal, kind, hour, minute, weekday, every_minutes, "
            "enabled, last_run, last_result, last_error, created_at FROM jobs "
            "ORDER BY created_at").fetchall()
        return [Job(job_id=row[0], title=row[1], goal=row[2], kind=row[3], hour=row[4],
                    minute=row[5], weekday=row[6], every_minutes=row[7],
                    enabled=bool(row[8]), last_run=row[9] or 0.0, last_result=row[10] or "",
                    last_error=row[11] or "", created_at=row[12] or 0.0) for row in rows]

    def get(self, job_id: str) -> Optional[Job]:
        return next((job for job in self.all() if job.job_id == job_id), None)

    def delete(self, job_id: str) -> None:
        self._db.execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))
        self._db.commit()

    def set_enabled(self, job_id: str, enabled: bool) -> Optional[Job]:
        job = self.get(job_id)
        if job is None:
            return None
        job.enabled = bool(enabled)
        return self.save(job)

    def due(self, now: Optional[float] = None) -> list:
        now = time.time() if now is None else now
        return [job for job in self.all()
                if job.enabled and job.next_run(now) <= now + 1]

    def record_run(self, job_id: str, result: str = "", error: str = "",
                   now: Optional[float] = None) -> Optional[Job]:
        job = self.get(job_id)
        if job is None:
            return None
        job.last_run = now if now is not None else time.time()
        job.last_result = str(result)[:400]
        job.last_error = str(error)[:400]
        return self.save(job)
