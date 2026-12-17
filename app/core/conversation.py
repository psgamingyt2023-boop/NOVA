"""What was said a moment ago, and what is still open, in every single prompt.

The bug this exists for: he said "I will upload some files into it", NOVA said
okay, and a few turns later "check" got "check what?". The recent turns alone are
not enough, because they get trimmed, and a small model will happily forget a
promise that is four lines back.

So two things are kept, separately:

  * the last few turns, verbatim, capped and cheap;
  * the open threads: a thing he said he would do, or a thing NOVA said it was
    waiting for. A thread stays open across turns, across a restart, and across
    history trimming, until it is closed, and it is injected into the prompt in
    plain words so the model cannot miss it.

Everything is stored locally in one sqlite file. The debug line says how many
turns and threads went into the last prompt, so this is never a guess.
"""
from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from typing import Optional

MAX_TURNS = 8                 # turns kept verbatim for the prompt
THREAD_DAYS = 14              # an open thread goes quiet after two weeks
PROMISE_LIMIT = 6             # open threads carried into one prompt

# "I will upload some files", "I'll send it tonight", "I am going to check".
HIS_PROMISE = re.compile(
    r"\bI(?:\s+will|\s+am\s+going\s+to|'ll|’ll|\s+need\s+to|\s+have\s+to)\s+"
    r"(.{4,120})", re.IGNORECASE)
# "I'll wait", "let me know when", "tell me when it is done", "ping me when".
NOVA_WAITING = re.compile(
    r"\b(?:I(?:'ll| will|’ll) wait|let me know (?:when|once|if)|tell me when|"
    r"ping me when|message me when|say (?:check|done) when)\b(.{0,120})",
    re.IGNORECASE)
DONE_WORDS = re.compile(
    r"\b(uploaded|done|finished|sent it|it's uploaded|i uploaded|completed)\b",
    re.IGNORECASE)


def describe_action(tool: str, args: dict, result: str = "") -> str:
    """One action in a sentence a person would say, not a tool call."""
    args = dict(args or {})
    tool = str(tool or "")
    if tool == "move_file":
        return "moved %s to %s" % (args.get("source", "a file"),
                                   args.get("destination", "somewhere else"))
    if tool == "copy_file":
        return "copied %s to %s" % (args.get("source", "a file"),
                                    args.get("destination", "somewhere else"))
    if tool == "make_folder":
        return "created the folder %s" % args.get("path", "")
    if tool == "list_folder":
        return "listed %s" % args.get("path", "a folder")
    if tool == "search_files":
        return "searched %s for %s" % (args.get("path", "a folder"),
                                       args.get("pattern", "files"))
    if tool == "read_calendar":
        return "read the calendar"
    if tool == "search_mail":
        return "searched the mail for %s" % (args.get("query", "something"),)
    if tool == "read_mail":
        return "read one email"
    if tool in ("open_app", "open_website"):
        return "opened %s" % (args.get("target") or args.get("url") or args.get("name")
                              or tool.replace("_", " "))
    detail = args.get("path") or args.get("source") or args.get("destination") or ""
    text = tool.replace("_", " ")
    return text + (" on " + str(detail) if detail else "")


def _keywords(text: str) -> set:
    stop = {"the", "and", "that", "this", "with", "into", "some", "will", "have",
            "about", "when", "then", "just", "from", "your", "you", "for", "are",
            "was", "were", "its", "it's", "not", "but", "all", "can", "now"}
    words = re.findall(r"[a-z0-9']{3,}", str(text or "").casefold())
    return {word for word in words if word not in stop}


class ConversationStore:
    """Turns and open threads, on disk, so a restart does not open cold."""

    def __init__(self, path, clock=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock or time.time
        self._db = sqlite3.connect(str(self.path))
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS actions (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "tool TEXT, args TEXT, result TEXT, ts REAL)")
        self._db.commit()
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS turns (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "role TEXT, text TEXT, at REAL)")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS threads (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "kind TEXT, text TEXT, keywords TEXT, opened_at REAL, closed_at REAL, "
            "last_seen REAL)")
        self._db.commit()
        self._last_context = ""

    # -- turns -------------------------------------------------------------
    def add_turn(self, role: str, text: str) -> None:
        role = "user" if str(role) == "user" else "assistant"
        body = str(text or "").strip()
        if not body:
            return
        now = self._clock()
        self._db.execute("INSERT INTO turns (role, text, at) VALUES (?, ?, ?)",
                         (role, body[:4000], now))
        # Keep the table small: this is a prompt buffer, not the archive.
        self._db.execute(
            "DELETE FROM turns WHERE id NOT IN (SELECT id FROM turns ORDER BY id DESC "
            "LIMIT 200)")
        self._db.commit()
        # A turn that says something is done closes the threads it names, whether
        # he says it or NOVA does.
        self.close_on_completion(body, now)
        if role == "user":
            self.note_promise(body, now)
        else:
            self.note_waiting(body, now)

    def recent_turns(self, limit: int = MAX_TURNS) -> list:
        rows = self._db.execute(
            "SELECT role, text, at FROM turns ORDER BY id DESC LIMIT ?",
            (max(1, limit),)).fetchall()
        return [{"role": row[0], "text": row[1], "at": row[2]} for row in reversed(rows)]

    # -- threads -----------------------------------------------------------
    def _open_thread(self, kind: str, text: str, now: float) -> None:
        body = str(text).strip()[:200]
        if not body:
            return
        key = " ".join(sorted(_keywords(body)))[:400]
        existing = self._db.execute(
            "SELECT id FROM threads WHERE kind = ? AND keywords = ? AND closed_at IS NULL",
            (kind, key)).fetchone()
        if existing:
            self._db.execute("UPDATE threads SET last_seen = ? WHERE id = ?",
                             (now, existing[0]))
            self._db.commit()
            return
        self._db.execute(
            "INSERT INTO threads (kind, text, keywords, opened_at, last_seen) "
            "VALUES (?, ?, ?, ?, ?)", (kind, body, key, now, now))
        self._db.commit()

    def note_promise(self, text: str, now: Optional[float] = None) -> None:
        now = self._clock() if now is None else now
        match = HIS_PROMISE.search(str(text or ""))
        if match:
            self._open_thread("his_promise", str(text).strip(), now)

    def note_waiting(self, text: str, now: Optional[float] = None) -> None:
        now = self._clock() if now is None else now
        match = NOVA_WAITING.search(str(text or ""))
        if match:
            self._open_thread("nova_waiting", str(text).strip(), now)

    def close_on_completion(self, text: str, now: Optional[float] = None) -> None:
        """A later message that says it is done closes the threads it names."""
        now = self._clock() if now is None else now
        body = str(text or "")
        if not DONE_WORDS.search(body):
            return
        words = _keywords(body)
        for row in self._db.execute(
                "SELECT id, keywords FROM threads WHERE closed_at IS NULL").fetchall():
            if words & set(str(row[1] or "").split()):
                self._db.execute("UPDATE threads SET closed_at = ? WHERE id = ?",
                                 (now, row[0]))
        self._db.commit()

    def open_threads(self, prompt: str = "", limit: int = PROMISE_LIMIT) -> list:
        cutoff = self._clock() - THREAD_DAYS * 86400
        rows = self._db.execute(
            "SELECT id, kind, text, keywords, opened_at FROM threads "
            "WHERE closed_at IS NULL AND opened_at >= ? ORDER BY opened_at DESC",
            (cutoff,)).fetchall()
        threads = [{"id": row[0], "kind": row[1], "text": row[2],
                    "keywords": row[3], "opened_at": row[4]} for row in rows]
        if not threads:
            return []
        words = _keywords(prompt)
        # A thread that shares words with this turn comes first, then the newest.
        threads.sort(key=lambda item: (not (words & set(str(item["keywords"]).split())),
                                       -float(item["opened_at"])))
        return threads[:limit]

    def close_thread(self, thread_id: int) -> None:
        self._db.execute("UPDATE threads SET closed_at = ? WHERE id = ?",
                         (self._clock(), int(thread_id)))
        self._db.commit()

    # -- the prompt block --------------------------------------------------
    def note_action(self, tool: str, args: dict, result: str = "",
                    now: Optional[float] = None) -> None:
        """Remember what NOVA just did on this PC, in the words he would use.

        "Do that again" and "no, the other one" are how people talk about the last thing
        that happened. Without this the model has the conversation but not the actions,
        so it asks which one he means about something it did ten seconds ago.
        """
        import json

        try:
            self._db.execute(
                "INSERT INTO actions(tool, args, result, ts) VALUES (?, ?, ?, ?)",
                (str(tool or ""), json.dumps(args or {}), str(result or "")[:300],
                 now if now is not None else self._clock()))
            # Three is enough to point at, and short enough to stay cheap.
            self._db.execute("DELETE FROM actions WHERE id NOT IN "
                             "(SELECT id FROM actions ORDER BY id DESC LIMIT 3)")
            self._db.commit()
        except sqlite3.Error:
            pass

    def recent_actions(self, limit: int = 3) -> list:
        import json

        rows = self._db.execute(
            "SELECT tool, args, result FROM actions ORDER BY id DESC LIMIT ?",
            (max(1, limit),)).fetchall()
        out = []
        for tool, args, result in rows:
            try:
                parsed = json.loads(args or "{}")
            except ValueError:
                parsed = {}
            out.append({"tool": tool, "args": parsed, "result": result or ""})
        return out

    def context_block(self, prompt: str = "") -> str:
        """What goes into the prompt: recent turns and every open thread."""
        turns = self.recent_turns()
        threads = self.open_threads(prompt)
        lines = []
        if turns:
            lines.append("What was just said in this conversation:")
            for turn in turns:
                who = "He said" if turn["role"] == "user" else "You said"
                lines.append("- " + who + ": " + str(turn["text"])[:300])
        if threads:
            lines.append("")
            lines.append("Still open from earlier in this conversation (do not ask "
                         "him what he means, and do not make him repeat it):")
            for thread in threads:
                if thread["kind"] == "his_promise":
                    lines.append("- He said he would: " + thread["text"][:200])
                else:
                    lines.append("- You told him you would wait for: "
                                 + thread["text"][:200])
        actions = self.recent_actions()
        if actions:
            lines.append("")
            lines.append("What you just did on this PC, newest first. If he says \"again\" "
                         "or \"the other one\", this is what he means:")
            for action in actions:
                lines.append("- " + describe_action(action["tool"], action["args"],
                                                    action["result"]))
        block = "\n".join(lines)
        self._last_context = (
            "Context: %d recent turns · %d open thread%s" %
            (len(turns), len(threads), "" if len(threads) == 1 else "s")
            + ((" · " + "; ".join(thread["text"][:40] for thread in threads[:2]))
               if threads else ""))
        return block

    def debug_line(self) -> str:
        return self._last_context

    def close(self) -> None:
        try:
            self._db.close()
        except sqlite3.Error:
            pass
