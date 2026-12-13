"""One short line, occasionally, because it has been a long time.

The rule that makes this care instead of nagging: it says something once, it
never repeats the same sentence, it respects a mode he sets, and it stops. No
lectures, no health advice he did not ask for, no comment about sleep every
night.

What it reacts to is observable: how long the app has been open, and what the
clock says. It does not infer a mood from keystrokes and it never claims to know
how he feels.
"""
import logging
from datetime import datetime

log = logging.getLogger("NOVA.care")

MODES = ("off", "rarely", "normal")
DEFAULT_MODE = "rarely"

# Thresholds in hours of one session.
LONG_SESSION_HOURS = {"rarely": 2.5, "normal": 1.5}
# Minutes between any two nudges.
COOLDOWN_MINUTES = {"rarely": 90, "normal": 45}

LONG_SESSION_LINES = (
    "You've been at this a while, sir. Stand up for a minute.",
    "Two hours deep, sir. Stretch, then back to it.",
    "Long stretch, sir. Water first.",
)
LATE_NIGHT_LINES = (
    "It's {time}, sir. Whatever's left will keep till morning.",
    "Late, sir. Sleep beats one more fix.",
    "It's {time}. Close the laptop, sir.",
)
# A line is short, calm, and never tells him what to do about his health.
MAX_LINE_CHARS = 90


class CareEngine:
    """Decide whether a care line is due, and which one it is."""

    def __init__(self, store, mode=DEFAULT_MODE, clock=None):
        self.store = store
        self.mode = mode if mode in MODES else DEFAULT_MODE
        self._clock = clock or datetime.now

    def set_mode(self, mode):
        if mode in MODES:
            self.mode = mode

    def _now(self):
        return self._clock()

    def _hours_since(self, started_at, now):
        if not started_at:
            return 0.0
        return max(0.0, (now - started_at).total_seconds() / 3600.0)

    def _minutes_since_last(self, now):
        last = self.store.care_last_shown()
        if not last:
            return None
        try:
            then = datetime.fromisoformat(last)
        except ValueError:
            return None
        if then.tzinfo is None:
            then = then.replace(tzinfo=now.tzinfo)
        return (now - then).total_seconds() / 60.0

    def _pick(self, lines, seen, **fields):
        for template in lines:
            line = template.format(**fields) if fields else template
            if line not in seen:
                return line[:MAX_LINE_CHARS]
        return None

    def due(self, session_started=None, now=None):
        """Return the one line to say, or None. Never raises."""
        if self.mode == "off":
            return None
        now = now or self._now()
        try:
            seen = self.store.care_seen()
            since_last = self._minutes_since_last(now)
            if since_last is not None and since_last < COOLDOWN_MINUTES.get(self.mode, 90):
                return None

            if 0 <= now.hour < 5:
                line = self._pick(LATE_NIGHT_LINES, seen, time=now.strftime("%I %p").lstrip("0"))
                if line:
                    return line

            threshold = LONG_SESSION_HOURS.get(self.mode, 2.5)
            if self._hours_since(session_started, now) >= threshold:
                return self._pick(LONG_SESSION_LINES, seen)
            return None
        except Exception:                                      # noqa: BLE001
            log.exception("Care check failed")
            return None

    def mark_shown(self, line, now=None):
        now = now or self._now()
        self.store.care_mark(line, now.isoformat())
