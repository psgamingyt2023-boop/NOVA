"""The one message he gets in the morning, and the calendar behind it.

Two jobs:
- Read a calendar. NOVA has no account to sign into here, so it reads an iCalendar
  feed: a local .ics file, or an https .ics address he pastes into Settings. Both
  are the same format every calendar app can export.
- Turn the day into one short message: what is on today, what NOVA did while he was
  away, and what is still open and waiting on him.

The rule that matters: never send an empty one. If there is nothing on the
calendar, nothing in the audit log from overnight and nothing open, there is no
brief, and the app stays quiet.
"""
from __future__ import annotations

import re
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

MAX_ICS_BYTES = 2 * 1024 * 1024
MAX_EVENTS = 40
_USER_AGENT = "NOVA-Calendar/1.0"

_ICS_LINE = re.compile(r"^(?P<name>[A-Z\-]+)(?:;[^:]*)?:(?P<value>.*)$")


def _unfold(text: str) -> List[str]:
    """iCalendar folds long lines with a leading space or tab."""
    lines: List[str] = []
    for raw in text.splitlines():
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _parse_when(value: str) -> tuple[Optional[datetime], bool]:
    """DTSTART/DTEND value to (datetime, all_day). Unreadable means (None, False)."""
    text = value.strip()
    if not text:
        return None, False
    if re.fullmatch(r"\d{8}", text):
        try:
            return datetime.strptime(text, "%Y%m%d"), True
        except ValueError:
            return None, True
    stamp = text.rstrip("Z")
    for pattern in ("%Y%m%dT%H%M%S", "%Y%m%dT%H%M"):
        try:
            return datetime.strptime(stamp, pattern), False
        except ValueError:
            continue
    return None, False


def parse_ics(text: str) -> List[Dict[str, Any]]:
    """The events in one iCalendar document, in file order."""
    events: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    for line in _unfold(str(text)):
        upper = line.strip().upper()
        if upper == "BEGIN:VEVENT":
            current = {"summary": "", "start": None, "end": None, "all_day": False,
                       "location": ""}
            continue
        if upper == "END:VEVENT":
            if current is not None and current["summary"]:
                events.append(current)
            current = None
            continue
        if current is None:
            continue
        match = _ICS_LINE.match(line.strip())
        if not match:
            continue
        name, value = match.group("name"), match.group("value")
        if name == "SUMMARY":
            current["summary"] = value.replace("\\,", ",").replace("\\n", " ").strip()[:200]
        elif name == "DTSTART":
            when, all_day = _parse_when(value)
            current["start"], current["all_day"] = when, all_day
        elif name == "DTEND":
            current["end"], _ = _parse_when(value)
        elif name == "LOCATION":
            current["location"] = value.replace("\\,", ",").strip()[:120]
    return events[:MAX_EVENTS]


def read_calendar(source: str, day: Optional[date] = None) -> List[Dict[str, Any]]:
    """Today's events from an .ics file or an https feed. Empty list on any failure."""
    source = str(source or "").strip()
    if not source:
        return []
    try:
        if source.casefold().startswith("https://"):
            request = urllib.request.Request(source, headers={"User-Agent": _USER_AGENT})
            with urllib.request.urlopen(request, timeout=15) as response:
                payload = response.read(MAX_ICS_BYTES + 1)
            if len(payload) > MAX_ICS_BYTES:
                return []
            text = payload.decode("utf-8", errors="replace")
        else:
            path = Path(source).expanduser()
            if not path.is_file():
                return []
            text = path.read_text(encoding="utf-8", errors="replace")[:MAX_ICS_BYTES]
    except (OSError, ValueError, urllib.error.URLError):
        return []
    target = day or date.today()
    todays = []
    for event in parse_ics(text):
        start = event.get("start")
        if start is None:
            continue
        if start.date() == target:
            todays.append(event)
    todays.sort(key=lambda item: (item.get("start") or datetime.max))
    return todays


def _clock(when: Optional[datetime]) -> str:
    return when.strftime("%H:%M") if when else ""


def build_morning_brief(*, events: Iterable[Dict[str, Any]] = (),
                        actions: Iterable[Dict[str, Any]] = (),
                        threads: Iterable[Dict[str, Any]] = (),
                        now: Optional[datetime] = None,
                        overnight_hours: int = 12) -> str:
    """One short message, or "" when there is genuinely nothing to say."""
    now = now or datetime.now()
    lines: List[str] = []

    events = list(events or [])
    if events:
        if len(events) == 1:
            lines.append("One thing on today:")
        else:
            lines.append(f"{len(events)} things on today:")
        for event in events[:6]:
            when = _clock(event.get("start"))
            prefix = "all day" if event.get("all_day") else when
            summary = str(event.get("summary") or "").strip()
            if not summary:
                continue
            line = f"  {prefix} · {summary}" if prefix else f"  {summary}"
            if event.get("location"):
                line += f" · {event['location']}"
            lines.append(line)
    since = now - timedelta(hours=max(1, int(overnight_hours)))
    overnight = []
    for action in actions or []:
        stamp = str(action.get("time") or "")
        try:
            when = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        if when >= since:
            overnight.append(action)
    if overnight:
        done = [item for item in overnight if str(item.get("decision")) != "deny"]
        refused = len(overnight) - len(done)
        tail = f" and refused {refused}" if refused else ""
        sample = ", ".join(
            f"{str(item.get('action') or '').replace('_', ' ')}"
            + (f" {item.get('target')}" if item.get("target") else "")
            for item in done[-3:]
        )
        if done:
            lines.append(f"While you were away I did {len(done)} thing"
                         + ("" if len(done) == 1 else "s") + tail
                         + (f": {sample}." if sample else "."))
        else:
            lines.append(f"While you were away I refused {refused} thing"
                         + ("" if refused == 1 else "s") + ".")

    threads = list(threads or [])
    if threads:
        first = " ".join(str(threads[0].get("content", "")).split())[:180]
        extra = "" if len(threads) == 1 else f" (+{len(threads) - 1} more)"
        lines.append(f"Still open from before: {first}{extra}.")

    if not lines:
        return ""
    if not events:
        lines.insert(0, "Nothing on the calendar today.")
    return "\n".join(["Morning, Sir."] + lines)
