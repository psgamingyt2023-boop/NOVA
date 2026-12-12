"""A structured record of his life, kept on his machine and shown to him.

This is deliberately not a chat log. Each row is one fact with a kind, where it
came from, and the date it was said or observed:

  person      someone he mentioned, and what they are to him
  preference  something he likes, dislikes or prefers, with the context it applies in
  thread      something he is carrying: a project, a problem, a plan
  day         a notable day, in his words
  self        something he has said about himself

The privacy rules are part of the data model, not a promise in a README:

  * every row carries a sensitivity of normal, personal or sensitive;
  * retrieval for an ordinary prompt returns only `normal` rows;
  * personal and sensitive rows are returned only when a turn explicitly asks
    for them, which is the caller passing allow_personal=True;
  * nothing here is ever included in an outbound message, a cloud payload or a
    share of any kind. There is no export path in this module at all;
  * deletion is a real DELETE, not a flag.

Nothing in here infers a mood from behaviour. A row records what he said, or it
records an observation with source="observed" and says what was observed.
"""
import json
import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.core.memory_store import is_sensitive

log = logging.getLogger("NOVA.personal_memory")

KINDS = ("person", "preference", "thread", "day", "self")
SENSITIVITY = ("normal", "personal", "sensitive")

# Family and relationships are personal by default: they are the part a person
# would least like to see turn up in a prompt.
PERSONAL_RELATIONSHIPS = {
    "sister", "brother", "mother", "mom", "mum", "father", "dad", "parents",
    "family", "wife", "husband", "girlfriend", "boyfriend", "partner", "son",
    "daughter", "cousin", "uncle", "aunt", "grandmother", "grandfather",
}
SENSITIVE_HINTS = (
    "hospital", "doctor", "diagnosis", "medicine", "therapy", "depressed",
    "anxious", "salary", "loan", "debt", "broke", "fight", "arguing", "breakup",
)

_RELATION = (
    r"(sister|brother|mother|mom|mum|father|dad|wife|husband|girlfriend|"
    r"boyfriend|partner|son|daughter|cousin|uncle|aunt|friend|boss|colleague|"
    r"teacher|mentor|classmate|roommate)"
)
_NAME = r"([A-Z][a-zA-Z]{1,20})"


def _now():
    return datetime.now(timezone.utc).isoformat()


def _clean(text):
    return " ".join(str(text or "").split())


def classify_sensitivity(kind, content, relationship=""):
    """Decide how private a row is. Conservative on purpose."""
    value = _clean(content).casefold()
    if any(hint in value for hint in SENSITIVE_HINTS):
        return "sensitive"
    if kind == "person" and relationship.casefold() in PERSONAL_RELATIONSHIPS:
        return "personal"
    if kind == "person":
        return "personal"
    if is_sensitive(value):
        return "sensitive"
    return "normal"


class PersonalMemory:
    """Structured personal records with real deletion and category exclusion."""

    def __init__(self, database_path):
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._create_schema()

    def _connect(self):
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def _create_schema(self):
        with self._connect() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    subject TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL,
                    context TEXT NOT NULL DEFAULT '',
                    sensitivity TEXT NOT NULL DEFAULT 'normal',
                    source TEXT NOT NULL DEFAULT 'said',
                    source_ref TEXT NOT NULL DEFAULT '',
                    stated_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS care_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    line TEXT NOT NULL UNIQUE,
                    shown_at TEXT NOT NULL
                )
            """)

    # -- writing -----------------------------------------------------------
    def remember(self, kind, content, subject="", context="", sensitivity=None,
                 source="said", source_ref="", stated_at=None):
        kind = str(kind)
        if kind not in KINDS:
            raise ValueError("Unknown record kind: " + kind)
        text = _clean(content)
        if not text:
            raise ValueError("A record needs content.")
        if len(text) > 400:
            text = text[:400].rsplit(" ", 1)[0]
        sensitivity = sensitivity or classify_sensitivity(kind, text, subject)
        if sensitivity not in SENSITIVITY:
            sensitivity = "personal"
        stamp = stated_at or _now()
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT id FROM records WHERE kind = ? AND content = ? AND subject = ?",
                (kind, text, _clean(subject)),
            ).fetchone()
            if existing:
                connection.execute(
                    "UPDATE records SET context = ?, updated_at = ? WHERE id = ?",
                    (_clean(context), _now(), existing["id"]),
                )
                return self.get(existing["id"])
            cursor = connection.execute(
                "INSERT INTO records(kind, subject, content, context, sensitivity,"
                " source, source_ref, stated_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (kind, _clean(subject), text, _clean(context), sensitivity,
                 str(source), str(source_ref), stamp, _now()),
            )
            record_id = cursor.lastrowid
        return self.get(record_id)

    def update(self, record_id, content=None, context=None, sensitivity=None, subject=None):
        fields, values = [], []
        if content is not None:
            fields.append("content = ?")
            values.append(_clean(content)[:400])
        if context is not None:
            fields.append("context = ?")
            values.append(_clean(context)[:400])
        if subject is not None:
            fields.append("subject = ?")
            values.append(_clean(subject)[:120])
        if sensitivity is not None:
            if sensitivity not in SENSITIVITY:
                raise ValueError("Unknown sensitivity: " + str(sensitivity))
            fields.append("sensitivity = ?")
            values.append(sensitivity)
        if not fields:
            return self.get(record_id)
        fields.append("updated_at = ?")
        values.append(_now())
        values.append(int(record_id))
        with self._connect() as connection:
            connection.execute(
                "UPDATE records SET " + ", ".join(fields) + " WHERE id = ?", values
            )
        return self.get(record_id)

    def forget(self, record_id):
        """A real delete. No tombstones, no soft flags, no copy left behind."""
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM records WHERE id = ?", (int(record_id),))
        return cursor.rowcount == 1

    def forget_all(self):
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM records")
        return cursor.rowcount

    # -- reading -----------------------------------------------------------
    def get(self, record_id):
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM records WHERE id = ?", (int(record_id),)
            ).fetchone()
        return dict(row) if row else None

    def all(self, limit=500, allow=None):
        allowed = tuple(allow or SENSITIVITY)
        placeholders = ",".join("?" for _ in allowed)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM records WHERE sensitivity IN (%s) "
                "ORDER BY id DESC LIMIT ?" % placeholders,
                (*allowed, max(1, min(int(limit), 1000))),
            ).fetchall()
        return [dict(row) for row in rows]

    def by_kind(self, kind, allow=None):
        return [row for row in self.all(limit=1000, allow=allow) if row["kind"] == kind]

    def people(self, allow=("normal", "personal")):
        return self.by_kind("person", allow=allow)

    def counts(self):
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT kind, sensitivity, COUNT(*) AS total FROM records "
                "GROUP BY kind, sensitivity"
            ).fetchall()
        return [dict(row) for row in rows]

    def relevant(self, query, limit=6, allow_personal=False):
        """Only the rows that bear on this turn, and only ones allowed to travel."""
        allowed = ("normal", "personal", "sensitive") if allow_personal else ("normal",)
        words = {word for word in re.findall(r"[\w'-]{3,}", _clean(query).casefold())}
        if not words:
            return []
        ranked = []
        for row in self.all(limit=500, allow=allowed):
            haystack = " ".join(
                (row["subject"], row["content"], row["context"])
            ).casefold()
            row_words = set(re.findall(r"[\w'-]{3,}", haystack))
            overlap = len(words & row_words)
            if overlap:
                ranked.append((overlap, row["id"], row))
        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [row for _score, _id, row in ranked[: max(1, min(int(limit), 20))]]

    def format_context(self, query, limit=6, allow_personal=False):
        """The block that may be sent to a model, or an empty string."""
        rows = self.relevant(query, limit=limit, allow_personal=allow_personal)
        if not rows:
            return ""
        lines = []
        for row in rows:
            line = "- (%s) %s" % (row["kind"], row["content"])
            if row["subject"]:
                line += " [about: %s]" % row["subject"]
            if row["context"]:
                line += " (context: %s)" % row["context"]
            lines.append(line)
        return (
            "Relevant things he told you, recorded locally on %s. Use only if it "
            "actually helps this turn, never list them back, never mention that you "
            "keep a record:\n" % datetime.now(timezone.utc).date().isoformat()
            + "\n".join(lines)
        )

    # -- care log ----------------------------------------------------------
    def care_seen(self):
        """Every care line already used, so none is ever repeated."""
        with self._connect() as connection:
            rows = connection.execute("SELECT line FROM care_log").fetchall()
        return {row["line"] for row in rows}

    def care_mark(self, line, shown_at=None):
        with self._connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO care_log(line, shown_at) VALUES (?, ?)",
                (_clean(line), shown_at or _now()),
            )

    def care_last_shown(self):
        with self._connect() as connection:
            row = connection.execute(
                "SELECT shown_at FROM care_log ORDER BY shown_at DESC LIMIT 1"
            ).fetchone()
        return row["shown_at"] if row else None

    # -- capture -----------------------------------------------------------
    def capture_from_message(self, text, source="said", source_ref=""):
        """Pull structured facts out of one message. Conservative by design.

        A pattern that does not clearly match records nothing. It never guesses a
        relationship, a feeling or a fact from tone.
        """
        value = _clean(text)
        if len(value) < 6:
            return []
        captured = []

        def add(kind, content, subject="", context=""):
            try:
                record = self.remember(
                    kind, content, subject=subject, context=context,
                    source=source, source_ref=source_ref,
                )
            except (ValueError, sqlite3.DatabaseError):
                log.exception("Could not record %s", kind)
                return
            if record:
                captured.append(record)

        lowered = value.casefold()

        # "my sister Riya", "my friend Arjun is a designer"
        for match in re.finditer(
            r"\bmy " + _RELATION + r"(?:\s+(?:is\s+)?(?:named\s+|called\s+)?" + _NAME + r")?",
            value,
        ):
            relationship, name = match.group(1), match.group(2)
            subject = name or relationship
            add("person", value[:240], subject=subject, context=relationship)

        # "Riya is my sister"
        for match in re.finditer(_NAME + r"\s+is\s+my\s+" + _RELATION, value):
            add("person", value[:240], subject=match.group(1), context=match.group(2))

        # "I love filter coffee", "I can't stand loud music"
        for match in re.finditer(
            r"\bi\s+(?:really\s+|kind of\s+|honestly\s+)?"
            r"(love|like|hate|prefer|can't stand|cannot stand|enjoy)\s+(.{3,120})",
            value, re.IGNORECASE,
        ):
            add("preference", value[:240], subject=match.group(1).casefold())

        # "I'm working on the installer", "trying to fix the mic"
        for match in re.finditer(
            r"\bi(?:'m| am)\s+(working on|trying to|building|learning|stuck on|"
            r"writing|fixing|debugging)\s+(.{3,160})",
            value, re.IGNORECASE,
        ):
            add("thread", value[:240], subject=match.group(1).casefold())

        # "today was rough", "today I shipped the installer"
        if re.search(r"\btoday\b", lowered):
            add("day", value[:240])

        # "I'm 26", "I live in Delhi" - about him
        for match in re.finditer(
            r"\bi(?:'m| am)\s+(?:a|an)?\s*(.{3,80})", value, re.IGNORECASE
        ):
            add("self", value[:240], subject="about him")

        return captured
