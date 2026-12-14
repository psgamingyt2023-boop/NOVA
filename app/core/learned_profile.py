"""Who he is, learned from how he actually talks.

Not a scripted personality. Every message he sends is stored, and the profile is
recomputed from those messages: how long his sentences are, how much Hinglish is
in them, which words he uses over and over, when he is usually at the machine,
what he asks for most. That profile is rendered into a few lines and put at the
top of the system prompt, so the answers drift towards him over time instead of
sounding like a manual.

The persona document in docs/persona.md stays the voice: this file only adds what
has been learned from him, and never replaces it.

Two rules this keeps:
- It only learns from what he wrote. Nothing is invented, and a profile with
  nothing in it renders as nothing rather than a made-up biography.
- It is small. A dozen lines of text at most, because every token spent on the
  profile is a token not spent on the answer.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable, List, Optional

MAX_STORED_MESSAGES = 4000
STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "if", "then", "so", "to", "of", "in",
    "on", "at", "for", "with", "is", "are", "was", "were", "be", "been", "it",
    "this", "that", "these", "those", "i", "you", "he", "she", "we", "they",
    "me", "my", "your", "our", "their", "do", "does", "did", "can", "could",
    "will", "would", "should", "have", "has", "had", "not", "no", "yes", "ok",
    "okay", "just", "now", "please", "sir", "nova", "bro", "kar", "karo", "hai",
    "ho", "ka", "ki", "ko", "se", "me", "mein", "kya", "aur", "bhi", "ek",
}
HINGLISH_MARKERS = {
    "hai", "hain", "kya", "kar", "karo", "karna", "kaise", "kyun", "kyu", "nahi",
    "haan", "acha", "theek", "thik", "bhai", "yaar", "abhi", "phir", "kal",
    "aaj", "matlab", "samajh", "bata", "batao", "chahiye", "hoga", "kro",
}


@dataclass
class Profile:
    messages: int = 0
    average_words: float = 0.0
    hinglish_share: float = 0.0
    common_words: List[str] = field(default_factory=list)
    usual_hours: List[int] = field(default_factory=list)
    favourite_targets: List[str] = field(default_factory=list)
    questions: int = 0

    @property
    def empty(self) -> bool:
        return self.messages < 3


def _words(text: str) -> List[str]:
    return re.findall(r"[A-Za-z][A-Za-z'\-]{1,}", str(text or "").lower())


def build_profile(rows: Iterable[dict]) -> Profile:
    """Everything the profile knows, from the messages themselves."""
    rows = [row for row in rows if str(row.get("role")) == "user"]
    if not rows:
        return Profile()
    word_counts = Counter()
    hour_counts = Counter()
    target_counts = Counter()
    hinglish = 0
    total_words = 0
    questions = 0
    for row in rows:
        text = str(row.get("text") or "")
        words = _words(text)
        total_words += len(words)
        for word in words:
            if word not in STOPWORDS:
                word_counts[word] += 1
        if any(word in HINGLISH_MARKERS for word in words):
            hinglish += 1
        if "?" in text:
            questions += 1
        stamp = str(row.get("at") or "")
        try:
            hour_counts[datetime.fromisoformat(stamp).hour] += 1
        except ValueError:
            pass
        for target in row.get("targets") or []:
            target_counts[str(target)] += 1
    return Profile(
        messages=len(rows),
        average_words=round(total_words / max(1, len(rows)), 1),
        hinglish_share=round(hinglish / max(1, len(rows)), 2),
        common_words=[word for word, _ in word_counts.most_common(8)],
        usual_hours=[hour for hour, _ in hour_counts.most_common(3)],
        favourite_targets=[name for name, _ in target_counts.most_common(3)],
        questions=questions,
    )


def _hour_phrase(hour: int) -> str:
    if 5 <= hour < 12:
        return "in the morning"
    if 12 <= hour < 17:
        return "in the afternoon"
    if 17 <= hour < 22:
        return "in the evening"
    return "late at night"


def render_profile(profile: Profile) -> str:
    """A handful of lines for the system prompt, or "" when there is nothing."""
    if profile.empty:
        return ""
    lines = ["How he talks, learned from his own messages:"]
    if profile.average_words:
        if profile.average_words <= 6:
            lines.append("- Short messages, often a handful of words. Answer in kind.")
        elif profile.average_words >= 20:
            lines.append("- He writes in full sentences and explains context. You can too.")
        else:
            lines.append("- Medium-length messages, direct and to the point.")
    if profile.hinglish_share >= 0.35:
        lines.append("- He mixes Hindi and English (Hinglish) often. Match that, "
                     "the way he does, without overdoing it.")
    elif profile.hinglish_share > 0.05:
        lines.append("- He uses a little Hinglish. An occasional Hindi word is natural; "
                     "do not switch languages on him.")
    else:
        lines.append("- He writes in English. Keep replies in English unless he changes.")
    if profile.common_words:
        lines.append("- Words he uses himself: " + ", ".join(profile.common_words[:6]) + ".")
    if profile.usual_hours:
        lines.append("- He is usually at the machine " + _hour_phrase(profile.usual_hours[0]) + ".")
    if profile.favourite_targets:
        lines.append("- Things he asks for most: " + ", ".join(profile.favourite_targets) + ".")
    if profile.questions and profile.messages >= 5:
        share = profile.questions / profile.messages
        if share >= 0.5:
            lines.append("- Most of what he sends is a question. Lead with the answer.")
    lines.append("- This is a description of his style, not a script: never mention it.")
    return "\n".join(lines)


class PersonaStore:
    """Every message he sends, and the profile built from them."""

    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path).expanduser()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS persona_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    at TEXT NOT NULL,
                    role TEXT NOT NULL,
                    text TEXT NOT NULL,
                    targets TEXT NOT NULL DEFAULT '[]'
                );
                CREATE TABLE IF NOT EXISTS persona_profile (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    built_at TEXT NOT NULL,
                    block TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
            """)

    def _connect(self):
        db = sqlite3.connect(str(self.database_path), timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def observe(self, role: str, text: str, targets: Optional[List[str]] = None,
                when: Optional[datetime] = None) -> bool:
        """Store one message. Returns False for anything not worth remembering."""
        clean = " ".join(str(text or "").split())[:2000]
        if len(clean) < 2:
            return False
        stamp = (when or datetime.now()).isoformat(timespec="seconds")
        with self._connect() as db:
            db.execute(
                "INSERT INTO persona_messages(at, role, text, targets) VALUES(?,?,?,?)",
                (stamp, str(role), clean, json.dumps(list(targets or []))),
            )
            db.execute(
                "DELETE FROM persona_messages WHERE id <= "
                "(SELECT max(id) - ? FROM persona_messages)", (MAX_STORED_MESSAGES,))
        return True

    def messages(self, limit: int = MAX_STORED_MESSAGES) -> List[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT at, role, text, targets FROM persona_messages "
                "ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        result = []
        for row in reversed(rows):
            try:
                targets = json.loads(row["targets"] or "[]")
            except json.JSONDecodeError:
                targets = []
            result.append({"at": row["at"], "role": row["role"], "text": row["text"],
                           "targets": targets if isinstance(targets, list) else []})
        return result

    def profile(self) -> Profile:
        return build_profile(self.messages())

    def system_block(self, refresh: bool = True) -> str:
        """The rendered profile, rebuilt once per turn and kept for the next."""
        if refresh:
            profile = self.profile()
            block = render_profile(profile)
            with self._connect() as db:
                db.execute(
                    "INSERT INTO persona_profile(id, built_at, block, payload) "
                    "VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                    "built_at=excluded.built_at, block=excluded.block, "
                    "payload=excluded.payload",
                    (datetime.now().isoformat(timespec="seconds"), block,
                     json.dumps({
                         "messages": profile.messages,
                         "average_words": profile.average_words,
                         "hinglish_share": profile.hinglish_share,
                         "common_words": profile.common_words,
                         "usual_hours": profile.usual_hours,
                         "favourite_targets": profile.favourite_targets,
                     })),
                )
            return block
        with self._connect() as db:
            row = db.execute("SELECT block FROM persona_profile WHERE id = 1").fetchone()
        return str(row["block"]) if row else ""

    def recall(self, query: str, limit: int = 3) -> List[str]:
        """Past lines that share words with what he just said, newest first."""
        wanted = {word for word in _words(query) if word not in STOPWORDS and len(word) > 3}
        if not wanted:
            return []
        scored = []
        for row in reversed(self.messages(limit=1200)):
            words = set(_words(row["text"]))
            overlap = len(wanted & words)
            if overlap:
                scored.append((overlap, row))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [row["text"][:240] for _, row in scored[:max(1, limit)]]
