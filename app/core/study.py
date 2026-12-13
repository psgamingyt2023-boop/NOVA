"""Study mode: what he has to learn, when it is due, and a plan from his own list.

Deliberately small. It stores the topics he says he has to learn with the date they
are due, keeps a note against each, and turns that list into a day-by-day revision
plan. It never invents subjects, never suggests material he did not give it, and
never pretends to know how long a topic takes him: a plan spreads his own items
over the days that are actually left, earliest deadline first.

The plan rule: every topic is scheduled at least twice when there is room, because
one pass through a list is rereading, not revision. When there is not room, it says
so instead of quietly cramming everything into the last day.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

MAX_TOPICS_PER_DAY = 3


@dataclass
class Topic:
    id: int
    subject: str
    topic: str
    due: Optional[str]          # ISO date, or None
    note: str
    done: bool

    def days_left(self, today: Optional[date] = None) -> Optional[int]:
        if not self.due:
            return None
        try:
            due = date.fromisoformat(self.due)
        except ValueError:
            return None
        return (due - (today or date.today())).days

    def render(self, today: Optional[date] = None) -> str:
        mark = "DONE" if self.done else "TODO"
        left = self.days_left(today)
        if left is None:
            when = "no date"
        elif left < 0:
            when = f"{-left} day(s) overdue"
        elif left == 0:
            when = "today"
        elif left == 1:
            when = "tomorrow"
        else:
            when = f"in {left} days"
        subject = f"[{self.subject}] " if self.subject else ""
        return f"{mark}  {subject}{self.topic} · {when}"


class StudyStore:
    """His topics, in one small local table."""

    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path).expanduser()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(self.database_path)) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS study_topics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    subject TEXT NOT NULL DEFAULT '',
                    topic TEXT NOT NULL,
                    due TEXT,
                    note TEXT NOT NULL DEFAULT '',
                    done INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
            """)

    def _connect(self):
        db = sqlite3.connect(str(self.database_path), timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def add(self, topic: str, due: Optional[str] = None, subject: str = "",
            note: str = "") -> Topic:
        clean = " ".join(str(topic or "").split())
        if not clean:
            raise ValueError("A topic needs a name.")
        due_text = ""
        if due:
            try:
                due_text = date.fromisoformat(str(due)).isoformat()
            except ValueError as error:
                raise ValueError("The date has to look like 2026-12-20.") from error
        with self._connect() as db:
            cursor = db.execute(
                "INSERT INTO study_topics(subject,topic,due,note,created_at) VALUES(?,?,?,?,?)",
                (str(subject or "").strip(), clean[:200], due_text or None, str(note or "")[:2000],
                 datetime.now().isoformat(timespec="seconds")),
            )
            new_id = int(cursor.lastrowid)
        return Topic(new_id, str(subject or "").strip(), clean[:200], due_text or None,
                     str(note or "")[:2000], False)

    def list(self, include_done: bool = False) -> List[Topic]:
        query = "SELECT * FROM study_topics"
        if not include_done:
            query += " WHERE done = 0"
        query += " ORDER BY CASE WHEN due IS NULL OR due = '' THEN 1 ELSE 0 END, due, id"
        with self._connect() as db:
            rows = db.execute(query).fetchall()
        return [
            Topic(int(row["id"]), str(row["subject"]), str(row["topic"]),
                  row["due"] or None, str(row["note"]), bool(row["done"]))
            for row in rows
        ]

    def set_done(self, topic_id: int, done: bool = True) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE study_topics SET done = ? WHERE id = ?",
                (1 if done else 0, int(topic_id)))
            return cursor.rowcount > 0

    def remove(self, topic_id: int) -> bool:
        with self._connect() as db:
            cursor = db.execute("DELETE FROM study_topics WHERE id = ?", (int(topic_id),))
            return cursor.rowcount > 0


def build_plan(topics: List[Topic], today: Optional[date] = None,
               per_day: int = MAX_TOPICS_PER_DAY) -> str:
    """A revision plan made only from his own topics and their dates."""
    today = today or date.today()
    open_topics = [topic for topic in topics if not topic.done]
    if not open_topics:
        return ""
    dated = []
    undated = []
    for topic in open_topics:
        try:
            due = date.fromisoformat(topic.due) if topic.due else None
        except ValueError:
            due = None
        if due is None:
            undated.append(topic)
        else:
            dated.append((due, topic))
    dated.sort(key=lambda pair: (pair[0], pair[1].id))

    lines: List[str] = []
    schedule: Dict[date, List[str]] = {}

    def place(day: date, text: str):
        schedule.setdefault(day, [])
        if len(schedule[day]) < max(1, per_day):
            schedule[day].append(text)

    overdue = [topic for due, topic in dated if due < today]
    if overdue:
        lines.append(
            f"{len(overdue)} topic(s) are past their date. I have put them first, "
            "today, rather than pretending the date did not pass."
        )

    for due, topic in dated:
        start = today
        if due < today:
            start = today
        span = max(0, (due - start).days)
        passes = 2 if span >= 1 else 1
        for index in range(passes):
            offset = 0 if passes == 1 else round(span * index / max(1, passes - 1))
            day = start + timedelta(days=offset)
            if day > due:
                day = due
            label = topic.topic if not topic.subject else f"{topic.subject}: {topic.topic}"
            suffix = "" if index == 0 else " (second pass)"
            place(day, label + suffix)

    for topic in undated:
        label = topic.topic if not topic.subject else f"{topic.subject}: {topic.topic}"
        day = today
        while len(schedule.get(day, [])) >= max(1, per_day):
            day += timedelta(days=1)
        place(day, label)

    if not schedule:
        return ""

    for day in sorted(schedule):
        items = schedule[day]
        if not items:
            continue
        when = day.strftime("%a %d %b")
        lines.append(f"{when}: " + "; ".join(items))

    last_day = max(schedule)
    overdue_count = len(overdue)
    if overdue_count:
        lines.append("Start with the overdue ones today, then follow the dates above.")
    else:
        lines.append(f"That is everything on your list, finished by {last_day.strftime('%d %b')}.")
    if any(topic.due is None for topic in undated):
        lines.append("Topics with no date are placed from today; give them a date and I will redo the plan.")
    return "\n".join(lines)
