"""Carry the last session into this one, without opening cold.

Three things, all read from the personal memory layer rather than the raw
transcript:

  * what he was working on, if it is still open;
  * what he was worried about, if he said so;
  * one follow-up question about the thing he did not finish.

The follow-up happens once per thread, never as a list, and never when nothing
is open.
"""
import logging
from datetime import datetime, timedelta, timezone

log = logging.getLogger("NOVA.session")

OPEN_KINDS = ("thread", "commitment")


def _recent(rows, days=21):
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    out = []
    for row in rows:
        try:
            stated = datetime.fromisoformat(str(row.get("stated_at", "")))
        except ValueError:
            continue
        if stated.tzinfo is None:
            stated = stated.replace(tzinfo=timezone.utc)
        if stated >= cutoff:
            out.append(row)
    return out


def open_threads(store, limit=3, days=21):
    """Things he was carrying that nothing later has closed."""
    rows = store.all(limit=200, allow=("normal", "personal"))
    threads = [row for row in _recent(rows, days) if row["kind"] in OPEN_KINDS]
    threads.sort(key=lambda row: row["stated_at"], reverse=True)
    return threads[:limit]


def opening_line(store, last_followup=None):
    """One line to open with, or an empty string when there is nothing to say."""
    threads = open_threads(store)
    if not threads:
        return ""
    thread = threads[0]
    if last_followup and str(last_followup) == str(thread["id"]):
        return ""
    text = str(thread["content"])
    lowered = text.casefold()
    if "installer" in lowered or "nova" in lowered:
        return "How did the installer go?"
    if "exam" in lowered or "study" in lowered or "college" in lowered:
        return "How's the studying going?"
    if thread["kind"] == "commitment":
        return "Did that thing you had to do get done?"
    return "How did that thing you were working on go?"


def followup_thread_id(store):
    threads = open_threads(store)
    return str(threads[0]["id"]) if threads else ""


def context_block(store, budget=700):
    """What the first turn of a session should know, in a few lines."""
    parts = []
    threads = open_threads(store, limit=2)
    if threads:
        parts.append("Still open from before: "
                     + "; ".join(row["content"][:120] for row in threads))
    try:
        summary = store.summary_text(budget=budget // 2)
    except Exception:                                          # noqa: BLE001
        summary = ""
    if summary:
        parts.append(summary)
    return "\n\n".join(parts)[:budget]


def remember_session(store, what_happened):
    """Close the loop: what this session was about, recorded as one thread row."""
    text = " ".join(str(what_happened or "").split())
    if len(text) < 8:
        return None
    try:
        return store.remember("thread", text[:240], subject="session", source="observed")
    except Exception:                                          # noqa: BLE001
        log.exception("Could not record the session")
        return None
