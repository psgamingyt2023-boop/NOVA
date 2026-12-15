"""Mail and calendar as real planner tools, reading what is already on his PC.

There is no mail account connected to NOVA, so this does not pretend to reach into
Gmail. It reads a mail folder he points it at: a folder of .eml files, or one
.mbox file. That is what an export from any mail client produces, and it means the
tool either has real messages to search or it is not offered to the planner at all.

Calendar is the same idea: the .ics feed he already set in Settings, whether a file
or an https address, read with the parser the morning brief already uses.

Both tools return text, and both refuse anything outside his home folder.
"""
from __future__ import annotations

import email
import email.policy
import mailbox
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping

from app.brain.contracts import Risk, ToolSpec
from app.core import brief
from app.core.file_tools import FileToolError, home_root, resolve_inside_home

MAX_RESULTS = 20
MAX_BODY = 4000


class MailToolError(Exception):
    """The mail folder cannot be read, with a reason he can act on."""


def _iter_messages(folder: Path):
    """Every message in a folder of .eml files or in one .mbox file."""
    if folder.is_file():
        try:
            box = mailbox.mbox(str(folder), create=False)
        except Exception as error:                             # noqa: BLE001
            raise MailToolError("That mbox file could not be opened (%s)."
                                % type(error).__name__)
        for message in box:
            yield message
        return
    if not folder.is_dir():
        raise MailToolError("%s is not a folder or an mbox file." % folder)
    for path in sorted(folder.glob("*.eml")):
        try:
            yield email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
        except Exception:                                  # noqa: BLE001
            continue


def _message_text(message) -> tuple:
    subject = str(message.get("subject", "") or "")
    sender = str(message.get("from", "") or "")
    when = str(message.get("date", "") or "")
    body = ""
    try:
        if message.is_multipart():
            for part in message.walk():
                if part.get_content_type() == "text/plain":
                    body = part.get_content()
                    break
        else:
            body = message.get_content()
    except Exception:                                          # noqa: BLE001
        body = ""
    return subject, sender, when, str(body or "")[:MAX_BODY]


def search_mail(folder: str, query: str) -> str:
    """Find messages whose subject, sender or body matches every word of the query."""
    path = resolve_inside_home(folder)
    words = [word for word in re.findall(r"[a-z0-9']{2,}", str(query or "").casefold())]
    if not words:
        raise MailToolError("A search needs at least one word.")
    hits = []
    for message in _iter_messages(path):
        subject, sender, when, body = _message_text(message)
        haystack = (subject + " " + sender + " " + body).casefold()
        if all(word in haystack for word in words):
            hits.append("%s | %s | %s | %s" % (when[:31], sender[:60], subject[:90],
                                               body.strip().replace("\n", " ")[:160]))
        if len(hits) >= MAX_RESULTS:
            break
    if not hits:
        return "No message in %s matched %s." % (folder, query)
    return "%d match(es) in %s:\n" % (len(hits), folder) + "\n".join(hits)


def read_mail(folder: str, index: int = 0) -> str:
    """One message in full, by its position in the folder."""
    path = resolve_inside_home(folder)
    wanted = max(0, int(index))
    for position, message in enumerate(_iter_messages(path)):
        if position != wanted:
            continue
        subject, sender, when, body = _message_text(message)
        return ("From: %s\nDate: %s\nSubject: %s\n\n%s"
                % (sender, when, subject, body.strip()))
    raise MailToolError("There is no message number %d in %s." % (wanted + 1, folder))


def read_calendar(source: str, days: int = 1) -> str:
    """The calendar for today (or the next few days) from the .ics he configured."""
    source = str(source or "").strip()
    if not source:
        raise MailToolError("No calendar is set up. Add an .ics file or link in Settings.")
    span = max(1, min(14, int(days or 1)))
    lines = []
    for offset in range(span):
        day = date.today() + timedelta(days=offset)
        events = brief.read_calendar(source, day)
        if not events:
            continue
        lines.append(day.strftime("%A %d %b") + ":")
        for event in events:
            start = event.get("start")
            when = start.strftime("%H:%M") if isinstance(start, datetime) and not \
                event.get("all_day") else "all day"
            where = (" at " + event["location"]) if event.get("location") else ""
            lines.append("  %s  %s%s" % (when, event.get("summary", ""), where))
    if not lines:
        return "Nothing on the calendar for the next %d day(s)." % span
    return "\n".join(lines)


def _validate_mail_search(args: Mapping[str, Any]) -> Mapping[str, Any]:
    folder = str(args.get("folder", "")).strip()
    resolve_inside_home(folder)
    return {"folder": folder, "query": str(args.get("query", "")).strip()[:200]}


def _validate_mail_read(args: Mapping[str, Any]) -> Mapping[str, Any]:
    folder = str(args.get("folder", "")).strip()
    resolve_inside_home(folder)
    try:
        index = int(args.get("index", 0))
    except (TypeError, ValueError):
        index = 0
    return {"folder": folder, "index": max(0, index)}


def _validate_calendar(args: Mapping[str, Any]) -> Mapping[str, Any]:
    try:
        days = int(args.get("days", 1))
    except (TypeError, ValueError):
        days = 1
    return {"days": max(1, min(14, days))}


MAIL_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="search_mail",
        description=("Search the mail folder he exported on this PC for messages "
                     "matching every word of a query. Returns one line per message."),
        risk=Risk.READ_ONLY,
        validate=_validate_mail_search,
        handler=search_mail,
        parameters={"type": "object",
                    "properties": {"folder": {"type": "string"},
                                   "query": {"type": "string"}},
                    "required": ["folder", "query"]},
    ),
    ToolSpec(
        name="read_mail",
        description="Read one message in full from that mail folder, by its position.",
        risk=Risk.READ_ONLY,
        validate=_validate_mail_read,
        handler=read_mail,
        parameters={"type": "object",
                    "properties": {"folder": {"type": "string"},
                                   "index": {"type": "integer"}},
                    "required": ["folder"]},
    ),
)

CALENDAR_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="read_calendar",
        description=("Read the calendar for the next few days from the .ics feed set in "
                     "Settings. Use it for anything about his schedule or meetings."),
        risk=Risk.READ_ONLY,
        validate=_validate_calendar,
        handler=read_calendar,
        parameters={"type": "object", "properties": {"days": {"type": "integer"}},
                    "required": []},
    ),
)


def register_mail_tools(registry, mail_folder: str = "") -> bool:
    """Register the mail tools, but only when there is a folder to read."""
    folder = str(mail_folder or "").strip()
    if not folder:
        return False
    try:
        resolve_inside_home(folder)
    except FileToolError:
        return False
    for spec in MAIL_TOOLS:
        registry.register(spec)
    return True


def register_calendar_tool(registry, source: str = "") -> bool:
    source = str(source or "").strip()
    if not source:
        return False
    for spec in CALENDAR_TOOLS:
        registry.register(spec)
    return True
