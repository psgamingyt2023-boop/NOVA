"""A structured, local record of his life, kept honest and kept visible.

Not a chat log. One row per fact, with a kind, a subject, the date, and where it
came from:

  person      someone he mentioned, the relationship, how he talks about them
  place       home, school, work, somewhere that matters
  preference  something he likes, dislikes or prefers, with the context it applies in
  commitment  something he said he would do, or that someone expects of him
  thread      something he is carrying: a project, a problem, a plan
  day         a notable day, in his words
  self        something he has said about himself
  state       how he says he is doing, on the day he said it

The rules that make this safe are in the code, not in a promise:

  * every row carries a sensitivity: normal, personal or sensitive;
  * an ordinary turn retrieves only normal rows, and only the ones that bear on
    that turn, never the whole store;
  * family and relationships are personal, health, money and conflict are
    sensitive, and neither travels in an ordinary prompt;
  * there is no export, share or send path in this module at all;
  * deletion is a real DELETE, including from the derived summary;
  * capture is automatic on every turn, and it never stores a secret.

Nothing here infers a mood from behaviour. A state row records what he said and
when he said it.
"""
import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.core.memory_store import is_sensitive

log = logging.getLogger("NOVA.personal_memory")

KINDS = ("person", "place", "preference", "commitment", "thread", "day", "self", "state")
SENSITIVITY = ("normal", "personal", "sensitive")

PERSONAL_RELATIONSHIPS = {
    "sister", "brother", "mother", "mom", "mum", "father", "dad", "parents",
    "family", "wife", "husband", "girlfriend", "boyfriend", "partner", "crush",
    "son", "daughter", "cousin", "uncle", "aunt", "grandmother", "grandfather",
}
SENSITIVE_HINTS = (
    "hospital", "doctor", "diagnosis", "medicine", "therapy", "depressed",
    "anxious", "salary", "loan", "debt", "broke", "fight", "arguing", "breakup",
    "panic attack", "prescription",
)
RELATIONSHIPS = (
    r"(sister|brother|mother|mom|mum|father|dad|wife|husband|girlfriend|"
    r"boyfriend|partner|crush|son|daughter|cousin|uncle|aunt|friend|boss|"
    r"colleague|teacher|mentor|classmate|roommate|fiance|fiancee)"
)
NAME = r"([A-Z][a-zA-Z]{1,20})"
PLACE_CONTEXTS = ("home", "school", "college", "work", "office", "hostel", "flat", "city")
HARD_DAY_WORDS = ("rough", "hard", "tired", "exhausted", "stressed", "overwhelmed",
                  "fed up", "done with", "long day", "bad day", "low")

NOISE = re.compile(
    r"^(ok|okay|k|hmm+|yes|no|yeah|nah|thanks|thank you|thx|ty|hi|hello|hey|"
    r"good morning|good night|good evening|bye|see you|lol|haha+|nice|cool|great|"
    r"what'?s the time|what time is it|how are you|who are you|ok sir|theek hai|"
    r"thik hai|haan|nahi|accha)[\s.!?]*$",
    re.IGNORECASE,
)
QUESTION_START = re.compile(r"^(what|when|where|who|why|how|which|can you|could you|"
                            r"would you|will you|do you|does|is it|are you)\b", re.IGNORECASE)

SECRET_PATTERNS = (
    re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    re.compile(r"\b(?:\d[ -]*?){13,19}\b"),
    re.compile(r"\b(?:otp|code|pin)\D{0,12}\d{4,8}\b", re.IGNORECASE),
    re.compile(r"(?:password|passwd|pwd)\s*[:=]\s*\S+", re.IGNORECASE),
)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _clean(text):
    return " ".join(str(text or "").split())


def scrub_secrets(text):
    """Remove anything that looks like a credential before it is stored."""
    value = str(text or "")
    for pattern in SECRET_PATTERNS:
        value = pattern.sub("[removed]", value)
    return _clean(value)


def looks_like_noise(text):
    """True for a turn that will not matter in a week."""
    value = _clean(text)
    if len(value) < 4:
        return True
    if NOISE.match(value):
        return True
    if QUESTION_START.match(value) and len(value) < 120:
        return True
    return False


def looks_personal(text):
    """A cheap gate for 'worth a closer look', used before any model call."""
    value = _clean(text).casefold()
    if looks_like_noise(value):
        return False
    markers = ("i ", "i'm", "i am", "my ", "we ", "me ", "mujhe", "mera", "meri",
               "yaar", "feel", "today", "aaj", "want to", "planning", "trying")
    return any(marker in " " + value + " " for marker in markers)


def classify_sensitivity(kind, content, relationship=""):
    """Decide how private a row is. Conservative on purpose."""
    value = _clean(content).casefold()
    if any(hint in value for hint in SENSITIVE_HINTS):
        return "sensitive"
    if kind in ("person", "state"):
        # A relationship and how he says he is doing are both his, not something
        # to hand a cloud model on an ordinary turn.
        return "personal"
    if is_sensitive(value):
        return "sensitive"
    return "normal"


def _clause(text, limit=40):
    """The part of a sentence that belongs to the fact, not the rest of the chat."""
    body = str(text or "").strip(" .,!")
    body = re.split(r"[,;:]", body, maxsplit=1)[0]
    cut = re.split(r"\b(?:and|but|because|so|then|tonight|today|tomorrow|yesterday|"
                   r"right now|now|rn|though|actually|anymore|any more)\b", body, maxsplit=1,
                   flags=re.IGNORECASE)[0]
    cut = cut.strip(" .,!")
    # "biryani a lot" is "biryani": the filler is not the fact.
    cut = re.sub(r"\s+(?:a lot|very much|so much|a bit|really|too)$", "", cut,
                 flags=re.IGNORECASE)
    if len(cut) > limit:
        cut = cut[:limit].rsplit(" ", 1)[0]
    return cut


def _place_note(text):
    """A place named in the same sentence, so a person fact carries it."""
    match = re.search(r"\bin\s+([A-Z][a-z]{2,20})", str(text or ""))
    return (" (" + match.group(1) + ")") if match else ""


def _tokens(text):
    return {word for word in re.findall(r"[a-z0-9']{3,}", _clean(text).casefold())}


def _similar(a, b):
    """Containment, not Jaccard: a new detail extends the old fact."""
    left, right = _tokens(a), _tokens(b)
    if not left or not right:
        return 0.0
    return len(left & right) / min(len(left), len(right))


_POSITIVE = ("love", "like", "enjoy", "prefer", "favourite", "favorite")
_NEGATIVE = ("hate", "dislike", "can't stand", "cannot stand", "avoid")


def _same_polarity(a, b):
    """'I love coffee' and 'I hate coffee' are two different facts."""
    left = _clean(a).casefold()
    right = _clean(b).casefold()
    return (any(word in left for word in _NEGATIVE)
            == any(word in right for word in _NEGATIVE))


class PersonalMemory:
    """Structured personal records with real deletion and category exclusion."""

    def __init__(self, database_path, backup_dir=None):
        self.database_path = str(database_path)
        self.backup_dir = Path(backup_dir) if backup_dir else None
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self.recovered_from = None
        self._summary_dirty = True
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
                    updated_at TEXT NOT NULL,
                    mentions INTEGER NOT NULL DEFAULT 1
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS care_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    line TEXT NOT NULL UNIQUE,
                    shown_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS summary (
                    section TEXT PRIMARY KEY,
                    text TEXT NOT NULL,
                    built_at TEXT NOT NULL,
                    source_rows INTEGER NOT NULL DEFAULT 0
                )
            """)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(records)")}
            if "mentions" not in columns:
                connection.execute(
                    "ALTER TABLE records ADD COLUMN mentions INTEGER NOT NULL DEFAULT 1"
                )

    # -- writing -----------------------------------------------------------
    def _find_existing(self, kind, subject, content):
        """The row this new fact belongs to, so the store updates instead of piling up."""
        subject_key = _clean(subject).casefold()
        with self._connect() as connection:
            if kind in ("person", "place") and subject_key:
                row = connection.execute(
                    "SELECT * FROM records WHERE kind = ? AND lower(subject) = ? "
                    "ORDER BY id DESC LIMIT 1", (kind, subject_key)
                ).fetchone()
                if row:
                    return dict(row)
            if kind in ("preference", "commitment", "thread", "self") and subject_key:
                # A changed fact about the same thing replaces the old one: one
                # row for "likes biryani", not one per mention.
                row = connection.execute(
                    "SELECT * FROM records WHERE kind = ? AND lower(subject) = ? "
                    "ORDER BY id DESC LIMIT 1", (kind, subject_key)
                ).fetchone()
                if row:
                    return dict(row)
            if kind in ("preference", "commitment", "thread", "self"):
                rows = connection.execute(
                    "SELECT * FROM records WHERE kind = ? ORDER BY id DESC LIMIT 200", (kind,)
                ).fetchall()
                for row in rows:
                    if _similar(row["content"], content) < 0.6:
                        continue
                    if kind == "preference" and not _same_polarity(row["content"], content):
                        continue
                    return dict(row)
            if kind in ("day", "state"):
                today = _now()[:10]
                row = connection.execute(
                    "SELECT * FROM records WHERE kind = ? AND substr(stated_at, 1, 10) = ? "
                    "AND content = ?", (kind, today, content)
                ).fetchone()
                if row:
                    return dict(row)
        return None

    def remember(self, kind, content, subject="", context="", sensitivity=None,
                 source="said", source_ref="", stated_at=None):
        kind = str(kind)
        if kind not in KINDS:
            raise ValueError("Unknown record kind: " + kind)
        text = scrub_secrets(content)
        if not text or text.strip("[removed] ").strip() == "":
            raise ValueError("A record needs content.")
        if len(text) > 400:
            text = text[:400].rsplit(" ", 1)[0]
        sensitivity = sensitivity or classify_sensitivity(kind, text, subject)
        if sensitivity not in SENSITIVITY:
            sensitivity = "personal"
        stamp = stated_at or _now()
        existing = self._find_existing(kind, subject, text)
        with self._connect() as connection:
            if existing:
                connection.execute(
                    "UPDATE records SET content = ?, context = ?, stated_at = ?, "
                    "updated_at = ?, mentions = mentions + 1, source = ? WHERE id = ?",
                    (text, _clean(context) or existing["context"], stamp, _now(),
                     str(source), existing["id"]),
                )
                record_id = existing["id"]
            else:
                cursor = connection.execute(
                    "INSERT INTO records(kind, subject, content, context, sensitivity,"
                    " source, source_ref, stated_at, updated_at, mentions)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
                    (kind, _clean(subject), text, _clean(context), sensitivity,
                     str(source), str(source_ref), stamp, _now()),
                )
                record_id = cursor.lastrowid
        self._summary_dirty = True
        return self.get(record_id)

    def update(self, record_id, content=None, context=None, sensitivity=None, subject=None):
        fields, values = [], []
        if content is not None:
            fields.append("content = ?")
            values.append(scrub_secrets(content)[:400])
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
        self.rebuild_summary()
        return self.get(record_id)

    def forget(self, record_id):
        """A real delete. No tombstones, no soft flags, no copy left behind."""
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM records WHERE id = ?", (int(record_id),))
        self.rebuild_summary()
        return cursor.rowcount == 1

    def forget_last(self):
        """'Forget that': the most recent fact, gone."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT id, content FROM records ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            connection.execute("DELETE FROM records WHERE id = ?", (row["id"],))
        self.rebuild_summary()
        return row["content"]

    def forget_about(self, term):
        """'Forget about X': everything mentioning X, in any field, really gone."""
        needle = _clean(term).casefold()
        if not needle:
            return 0
        with self._connect() as connection:
            rows = connection.execute("SELECT id, subject, content, context FROM records").fetchall()
            doomed = [
                row["id"] for row in rows
                if needle in (row["subject"] or "").casefold()
                or needle in (row["content"] or "").casefold()
                or needle in (row["context"] or "").casefold()
            ]
            for record_id in doomed:
                connection.execute("DELETE FROM records WHERE id = ?", (record_id,))
        self.rebuild_summary()
        return len(doomed)

    def forget_all(self):
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM records")
        self.rebuild_summary()
        return cursor.rowcount

    # -- the derived profile ------------------------------------------------
    def rebuild_summary(self):
        """Fold the rows into a short profile. Derived, rebuildable, never a source."""
        rows = self.all(limit=2000, allow=SENSITIVITY)
        sections = {}
        now = _now()

        people = [row for row in rows if row["kind"] == "person"]
        if people:
            sections["people"] = "\n".join(
                "- %s%s: %s [%s]" % (row["subject"] or "someone",
                                     (" (" + row["context"] + ")") if row["context"] else "",
                                     row["content"][:120], row["stated_at"][:10])
                for row in people[:12]
            )

        places = [row for row in rows if row["kind"] == "place"]
        if places:
            sections["places"] = "\n".join(
                "- %s%s [%s]" % (row["subject"] or row["content"][:60],
                                 (" (" + row["context"] + ")") if row["context"] else "",
                                 row["stated_at"][:10])
                for row in places[:10]
            )

        prefs = [row for row in rows if row["kind"] == "preference"]
        if prefs:
            sections["preferences"] = "\n".join(
                "- %s [%s]" % (row["content"][:140], row["stated_at"][:10])
                for row in prefs[:15]
            )

        commitments = [row for row in rows if row["kind"] in ("commitment", "thread")]
        if commitments:
            sections["carrying"] = "\n".join(
                "- %s [%s]" % (row["content"][:140], row["stated_at"][:10])
                for row in commitments[:15]
            )

        states = [row for row in rows if row["kind"] == "state"]
        if states:
            sections["how he has been"] = "\n".join(
                "- %s [%s]" % (row["content"][:140], row["stated_at"][:10])
                for row in states[:10]
            )

        with self._connect() as connection:
            connection.execute("DELETE FROM summary")
            for section, text in sections.items():
                connection.execute(
                    "INSERT INTO summary(section, text, built_at, source_rows) VALUES (?, ?, ?, ?)",
                    (section, text, now, len(rows)),
                )
        self._summary_dirty = False
        return sections

    def summary(self):
        if getattr(self, "_summary_dirty", False):
            return self.rebuild_summary()
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT section, text FROM summary ORDER BY section"
            ).fetchall()
        if not rows:
            return self.rebuild_summary()
        return {row["section"]: row["text"] for row in rows}

    def summary_text(self, budget=1600):
        sections = self.summary()
        if not sections:
            return ""
        parts = ["What NOVA knows, condensed:"]
        for section, text in sections.items():
            parts.append(section.capitalize() + ":\n" + text)
        return "\n".join(parts)[:budget]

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
        allowed = SENSITIVITY if allow_personal else ("normal",)
        text = _clean(query)
        words = _tokens(text)
        lowered = text.casefold()
        hard_day = any(word in lowered for word in HARD_DAY_WORDS)
        place_hint = next((place for place in PLACE_CONTEXTS if place in lowered), "")
        if not words and not hard_day:
            return []
        ranked = []
        for row in self.all(limit=500, allow=allowed):
            haystack = " ".join((row["subject"], row["content"], row["context"]))
            row_words = _tokens(haystack)
            score = len(words & row_words)
            if row["kind"] == "person" and row["subject"] and row["subject"].casefold() in lowered:
                score += 3
            if row["kind"] == "place" and place_hint and place_hint in (row["context"] or "").casefold():
                score += 3
            if hard_day and row["kind"] in ("state", "preference"):
                score += 2
            if row["kind"] == "commitment" and score:
                score += 1
            if score:
                ranked.append((score, row["id"], row))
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
            line += " (said %s)" % row["stated_at"][:10]
            lines.append(line)
        return (
            "Relevant things he told you, recorded locally. Use only if it helps this "
            "turn, never list them back, never mention that you keep a record:\n"
            + "\n".join(lines)
        )

    # -- capture -----------------------------------------------------------
    def capture_from_message(self, text, source="said", source_ref=""):
        """Pull the few facts worth keeping out of one message.

        What it stores is a short fact, not the sentence it came from: "likes
        biryani", "his sister is named Priya", "has to call the bank". The raw
        conversation stays in the conversation store, separate from this. A fact
        that changes is updated in place, so ten mentions of the same preference
        leave one row, not ten.
        """
        raw = _clean(text)
        if looks_like_noise(raw):
            return []
        value = scrub_secrets(raw)
        if len(value) < 6:
            return []
        captured = []

        def add(kind, content, subject="", context=""):
            body = str(content).strip(" .,!")
            if len(body) < 4:
                return
            try:
                record = self.remember(kind, body, subject=subject, context=context,
                                       source=source, source_ref=source_ref)
            except (ValueError, sqlite3.DatabaseError):
                log.exception("Could not record %s", kind)
                return
            if record:
                captured.append(record)

        for match in re.finditer(
            r"\bmy " + RELATIONSHIPS + r"(?:\s+(?:is\s+)?(?:named\s+|called\s+)?" + NAME + r")?",
            value,
        ):
            relationship, name = match.group(1), match.group(2)
            before = value[:match.start()].rstrip()
            named_before = bool(re.search(r"[A-Z][a-z]+\s+is$", before))
            if name:
                add("person", "%s is his %s%s" % (name, relationship, _place_note(value)),
                    subject=name, context=relationship)
            elif not named_before:
                add("person", "has a %s" % relationship, subject=relationship,
                    context=relationship)

        for match in re.finditer(NAME + r"\s+is\s+my\s+" + RELATIONSHIPS, value):
            add("person", "%s is his %s%s" % (match.group(1), match.group(2),
                                              _place_note(value)),
                subject=match.group(1), context=match.group(2))

        for match in re.finditer(r"\bi\s+(?:live|stay)\s+in\s+(.{2,60})", value,
                                 re.IGNORECASE):
            place = match.group(1).strip(" .,!")
            add("place", "lives in " + place, subject="home", context="home")
        for match in re.finditer(r"\bi\s+(?:study|go to school)\s+(?:at|in)\s+(.{2,60})",
                                 value, re.IGNORECASE):
            place = match.group(1).strip(" .,!")
            add("place", "studies at " + place, subject="school", context="school")
        for match in re.finditer(
            r"\b(?:my|our)\s+(home|school|college|hostel|flat|office)\s+is\s+(.{3,80})",
            value, re.IGNORECASE,
        ):
            add("place", "%s is %s" % (match.group(1).casefold(), match.group(2).strip(" .,!")),
                subject=match.group(1).casefold(), context=match.group(1).casefold())

        for match in re.finditer(
            r"\bi\s+(?:really\s+|kind of\s+|honestly\s+)?"
            r"(love|like|hate|prefer|can't stand|cannot stand|enjoy|"
            r"don't like|do not like|don't love|do not love)\s+(.{3,80})",
            value, re.IGNORECASE,
        ):
            verb = match.group(1).casefold()
            thing = _clause(match.group(2))
            negative = verb in ("hate", "can't stand", "cannot stand", "don't like",
                                "do not like", "don't love", "do not love")
            add("preference", "%s %s" % ("does not like" if negative else
                                         "prefers" if verb == "prefer" else "likes", thing),
                subject=thing.casefold()[:60])

        for match in re.finditer(
            r"\bi(?:'m| am)\s+(working on|trying to|building|learning|stuck on|"
            r"writing|fixing|debugging)\s+(.{3,120})", value, re.IGNORECASE,
        ):
            add("thread", "%s %s" % (match.group(1).casefold(), match.group(2).strip(" .,!")),
                subject=match.group(2).casefold()[:60])

        for match in re.finditer(
            r"\bi\s+(?:have to|need to|must|promised|said i would|said i'd|gotta)\s+(.{3,120})",
            value, re.IGNORECASE,
        ):
            add("commitment", "has to " + match.group(1).strip(" .,!"), subject="due")

        for match in re.finditer(
            r"\bi(?:'m| am| feel)\s+(?:really\s+|so\s+|very\s+)?"
            r"(tired|exhausted|stressed|overwhelmed|fed up|low|anxious|happy|"
            r"sad|angry|worried)\b", value, re.IGNORECASE,
        ):
            add("state", "felt " + match.group(1).casefold(), subject="mood")

        for match in re.finditer(
            r"\bi\s+(?:am|'m)\s+(?:a|an)\s+([a-z][a-z ]{2,40})", value,
            re.IGNORECASE,
        ):
            role = _clause(match.group(1))
            if role:
                add("self", "is a " + role, subject="about him")

        # Health is a fact worth keeping and never worth sharing: the content
        # keeps the word that makes it sensitive, and nothing else.
        for match in re.finditer(
            r"\b(hospital|doctor|medicine|surgery|diagnosed|fever|migraine|"
            r"depression|depressed|therapy|anxiety|anxious|ill|sick)\b", value,
            re.IGNORECASE,
        ):
            add("state", "mentioned " + match.group(1).casefold(), subject="health")

        for match in re.finditer(r"\bi(?:'m| am)\s+(\d{1,2})\b", value, re.IGNORECASE):
            add("self", "is " + match.group(1), subject="age")

        if re.search(r"\btoday\b|\baaj\b", value.casefold()):
            add("day", value.strip(" .,!")[:60], subject="today")

        return captured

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

    # -- permanence --------------------------------------------------------
    def set_backup_dir(self, folder):
        self.backup_dir = Path(folder) if folder else None
        return self.backup_dir

    def backup_to(self, folder=None):
        """A consistent copy of the database, for a reinstall or a new machine."""
        target_dir = Path(folder) if folder else self.backup_dir
        if not target_dir:
            return None
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target = Path(target_dir) / ("personal-%s.sqlite3" % stamp)
        source = sqlite3.connect(self.database_path)
        try:
            destination = sqlite3.connect(str(target))
            try:
                source.backup(destination)
            finally:
                destination.close()
        finally:
            source.close()
        return target

    def restore_from(self, path):
        """Put a backup back, replacing this store. Refuses a file that is not one."""
        candidate = Path(path)
        if not candidate.is_file():
            raise ValueError("No backup at " + str(candidate))
        probe = sqlite3.connect(str(candidate))
        try:
            probe.execute("SELECT count(*) FROM records").fetchone()
        except sqlite3.DatabaseError as error:
            raise ValueError("That file is not a NOVA memory backup: " + str(error))
        finally:
            probe.close()
        source = sqlite3.connect(str(candidate))
        try:
            destination = sqlite3.connect(self.database_path)
            try:
                source.backup(destination)
            finally:
                destination.close()
        finally:
            source.close()
        self._create_schema()
        self.rebuild_summary()
        return True

    @staticmethod
    def latest_backup(folder):
        target = Path(folder) if folder else None
        if not target or not target.is_dir():
            return None
        files = sorted(Path(target).glob("personal-*.sqlite3"))
        return files[-1] if files else None
