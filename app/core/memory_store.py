"""Private, local-only long-term memory for NOVA.

Memories are stored in a small SQLite database on this PC. Nothing is
automatically uploaded. Casual memory candidates require user confirmation.
"""
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


SENSITIVE_PATTERNS = (
    r"\b(password|passcode|pin code|api key|secret key|recovery phrase)\b",
    r"\b(diagnosis|medical condition|medication|prescription|mental health|therapy)\b",
    r"\b(religion|religious|political party|political affiliation|sexual orientation)\b",
    r"\b(bank account|credit card|debit card|passport number|aadhaar|social security)\b",
)
CANDIDATE_PATTERNS = (
    r"\bmy dream is (?:to )?(.{4,240})",
    r"\bi (?:really )?want to visit (.{4,200})",
    r"\bi (?:really )?want to go to (.{4,200})",
    r"\bmy goal is (?:to )?(.{4,240})",
    r"\bi (?:really )?love (.{4,200})",
    r"\bi prefer (.{4,200})",
    r"\bi like (.{4,200})",
)


def is_sensitive(text):
    value = str(text)
    return any(re.search(pattern, value, re.IGNORECASE) for pattern in SENSITIVE_PATTERNS)


def suggest_memory(text):
    """Return a concise candidate for user review, or None."""
    value = " ".join(str(text).strip().split())
    if not value or is_sensitive(value):
        return None
    for pattern in CANDIDATE_PATTERNS:
        match = re.search(pattern, value, re.IGNORECASE)
        if match:
            candidate = match.group(1).strip(" .,!;:")
            if 4 <= len(candidate) <= 240 and not is_sensitive(candidate):
                return candidate
    return None



def infer_category(text):
    value = str(text).casefold()
    if any(word in value for word in ("visit", "travel", "trip", "holiday", "vacation", "destination", "place to go")):
        return "travel"
    if any(word in value for word in ("goal", "career", "become", "profession", "developer", "engineer")):
        return "goal"
    if any(word in value for word in ("prefer", "like", "love", "favourite", "favorite")):
        return "preference"
    if "dream" in value:
        return "dream"
    return "personal note"


MEMORY_TOPIC_GROUPS = (
    {"travel", "trip", "holiday", "vacation", "destination", "visit", "places", "journey"},
    {"career", "goal", "job", "profession", "work", "future", "developer", "engineer"},
    {"hobby", "hobbies", "interest", "interests", "like", "love", "enjoy"},
)


class MemoryStore:
    def __init__(self, database_path):
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    category TEXT NOT NULL DEFAULT 'general',
                    created_at TEXT NOT NULL
                )
            """)

    def _connect(self):
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.execute("PRAGMA journal_mode=WAL")
        return connection

    def add(self, content, category="general"):
        value = " ".join(str(content).strip().split())
        if not value:
            raise ValueError("Memory cannot be empty.")
        if len(value) > 240:
            raise ValueError("Memory is limited to 240 characters.")
        if is_sensitive(value):
            raise ValueError("NOVA will not save passwords, secrets, or sensitive personal details.")
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO memories(content, category, created_at) VALUES (?, ?, ?)",
                (value, str(category)[:40], datetime.now(timezone.utc).isoformat()),
            )
            row = connection.execute(
                "SELECT id FROM memories WHERE content = ?", (value,)
            ).fetchone()
        return {"id": row[0], "added": cursor.rowcount == 1, "content": value}

    def list_all(self, limit=200):
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, content, category, created_at FROM memories "
                "ORDER BY id DESC LIMIT ?", (max(1, min(int(limit), 500)),)
            ).fetchall()
        return [
            {"id": row[0], "content": row[1], "category": row[2], "created_at": row[3]}
            for row in rows
        ]

    def delete(self, memory_id):
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM memories WHERE id = ?", (int(memory_id),))
        return cursor.rowcount == 1

    def clear(self):
        with self._connect() as connection:
            connection.execute("DELETE FROM memories")

    def relevant(self, query, limit=8):
        """Simple transparent keyword matching; no embeddings or cloud service."""
        query_words = {
            word.casefold() for word in re.findall(r"[\w'-]{3,}", str(query))
        }
        expanded_query = set(query_words)
        for group in MEMORY_TOPIC_GROUPS:
            if query_words & group:
                expanded_query.update(group)
        memories = self.list_all(limit=500)
        ranked = []
        for memory in memories:
            words = set(re.findall(r"[\w'-]{3,}", memory["content"].casefold()))
            words.add(memory["category"].casefold())
            overlap = len(expanded_query & words)
            if overlap:
                ranked.append((overlap, memory["id"], memory["content"]))
        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [item[2] for item in ranked[:max(1, min(int(limit), 20))]]

    def format_context(self, query, limit=8):
        memories = self.relevant(query, limit=limit)
        if not memories:
            return ""
        lines = "\n".join(f"- {item}" for item in memories)
        return (
            "Relevant user-approved local memories (use only when relevant; "
            "do not assume they are permanent or infer extra personal details):\n"
            + lines
        )
