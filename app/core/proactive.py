"""Proactive conversation with a dial, not a chatty loop.

The rule this engine follows: say something only when there is a reason, and only
when the moment allows it. Every unprompted line has a trigger, a reason recorded
in the audit log, and a way to be silenced for good.

Suppression wins over every trigger: off, quiet hours, a snooze, a call, a
full-screen app, a minimum gap, an hourly cap, or the user simply not being at
the desk. A trigger that cannot be justified produces silence, not small talk.
"""
from __future__ import annotations

import json
import os
import random
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

MODES = ("off", "rarely", "normal")

# Three phrasings per trigger, so the same opening never repeats back to back.
OPENINGS: dict[str, tuple[dict[str, str], ...]] = {
    "long_focus": (
        {"id": "lf-1", "text": "Sir, you have been in {app} for about {minutes} minutes. "
                               "Want me to note where you are so you can pick it up later?"},
        {"id": "lf-2", "text": "That is a long stretch on {short_title}, Sir. "
                               "Two minutes away from the screen would do you good."},
        {"id": "lf-3", "text": "Still deep in {app}, Sir. If something is stuck, "
                               "say it out loud and I will take a look."},
    ),
    "project_recall": (
        {"id": "pr-1", "text": "Back on {project}, Sir. You mentioned it before; "
                               "shall I bring that note up?"},
        {"id": "pr-2", "text": "{project} again, Sir. Say the word if you want the "
                               "context I already have."},
    ),
    "back_again": (
        {"id": "ba-1", "text": "Welcome back, Sir. You were away for a while; "
                               "shall I summarise where we stopped?"},
        {"id": "ba-2", "text": "You are back, Sir. I kept everything as it was."},
    ),
}


@dataclass
class ProactiveSettings:
    mode: str = "rarely"                 # off | rarely | normal
    quiet_start_hour: int = 22
    quiet_end_hour: int = 8
    min_gap_minutes: int = 45
    max_per_hour: int = 1
    normal_after_minutes: int = 90
    rarely_after_minutes: int = 180
    away_after_seconds: float = 900.0    # idle this long means he is not there
    back_after_seconds: float = 600.0    # idle this long then activity = he is back
    snooze_minutes: int = 60

    def normalised(self) -> "ProactiveSettings":
        mode = self.mode if self.mode in MODES else "rarely"
        return ProactiveSettings(
            mode=mode,
            quiet_start_hour=int(self.quiet_start_hour) % 24,
            quiet_end_hour=int(self.quiet_end_hour) % 24,
            min_gap_minutes=max(1, int(self.min_gap_minutes)),
            max_per_hour=max(1, int(self.max_per_hour)),
            normal_after_minutes=max(15, int(self.normal_after_minutes)),
            rarely_after_minutes=max(30, int(self.rarely_after_minutes)),
            away_after_seconds=max(60.0, float(self.away_after_seconds)),
            back_after_seconds=max(60.0, float(self.back_after_seconds)),
            snooze_minutes=max(1, int(self.snooze_minutes)),
        )


def in_quiet_hours(settings: ProactiveSettings, hour: int) -> bool:
    start, end = settings.quiet_start_hour, settings.quiet_end_hour
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end          # wraps midnight


class ProactiveEngine:
    """Decides whether NOVA may speak first, and what it would say."""

    def __init__(self, settings: Optional[ProactiveSettings] = None,
                 state_path: Optional[str | os.PathLike[str]] = None,
                 clock=time.time, audit=None, rng: Optional[random.Random] = None) -> None:
        self.settings = (settings or ProactiveSettings()).normalised()
        self.state_path = Path(state_path) if state_path else None
        self.clock = clock
        self.audit = audit
        self.rng = rng or random.Random()
        self._state = self._load()
        self._last_idle = 0.0

    # -- persistence -------------------------------------------------------
    def _load(self) -> dict[str, Any]:
        state: dict[str, Any] = {"used": [], "last_line_at": 0.0,
                                 "recent_lines": [], "snooze_until": 0.0,
                                 "mode": self.settings.mode}
        if self.state_path and self.state_path.is_file():
            try:
                stored = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    state.update({k: stored.get(k, state[k]) for k in state})
            except (OSError, ValueError):
                pass
        if state.get("mode") in MODES:
            self.settings.mode = state["mode"]
        return state

    def _save(self) -> None:
        if not self.state_path:
            return
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
        except OSError:
            pass

    # -- controls the user owns -------------------------------------------
    def mode(self) -> str:
        return self.settings.mode

    def set_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.settings.mode = mode
        self._state["mode"] = mode
        self._save()

    def snooze(self, minutes: Optional[int] = None) -> float:
        minutes = self.settings.snooze_minutes if minutes is None else max(1, int(minutes))
        self._state["snooze_until"] = self.clock() + minutes * 60
        self._save()
        return self._state["snooze_until"]

    def silence(self) -> None:
        """The one call that guarantees quiet: no proactive lines at all."""
        self.set_mode("off")

    # -- the decision ------------------------------------------------------
    def consider(self, context, memory_hint: str = "",
                 now: Optional[datetime] = None) -> Optional[dict[str, Any]]:
        """Return the line to say, or None. Never raises."""
        stamp = now or datetime.fromtimestamp(self.clock())
        blocked = self._suppressed(context, stamp)
        if blocked:
            self._last_idle = float(getattr(context, "idle_seconds", 0.0) or 0.0)
            return None

        trigger = self._trigger(context, memory_hint)
        self._last_idle = float(getattr(context, "idle_seconds", 0.0) or 0.0)
        if not trigger:
            return None

        opening = self._pick(trigger)
        if opening is None:
            return None
        text = opening["text"].format(
            app=str(getattr(context, "app", "") or "this window"),
            minutes=int(float(getattr(context, "session_minutes", 0.0) or 0.0)),
            short_title=str(getattr(context, "title", "") or "this window")[:40],
            project=memory_hint[:40] or "this project",
        )
        when = self.clock()
        self._state["last_line_at"] = when
        self._state["recent_lines"] = (list(self._state.get("recent_lines") or []) + [when])[-20:]
        used = list(self._state.get("used") or [])
        used.append(opening["id"])
        self._state["used"] = used[-50:]
        self._save()
        if self.audit is not None:
            try:
                self.audit.record(action="proactive_line", target=trigger,
                                  decision="allow", route="auto",
                                  detail=f"{opening['id']}: {text[:120]}")
            except Exception:                                # noqa: BLE001
                pass
        return {"id": opening["id"], "trigger": trigger, "text": text}

    # -- internals ---------------------------------------------------------
    def _suppressed(self, context, stamp: datetime) -> Optional[str]:
        settings = self.settings
        if settings.mode == "off":
            return "mode is off"
        if in_quiet_hours(settings, stamp.hour):
            return "quiet hours"
        if float(self._state.get("snooze_until") or 0) > self.clock():
            return "snoozed"
        if getattr(context, "on_call", False):
            return "on a call"
        if getattr(context, "fullscreen", False):
            return "full-screen app"
        if float(getattr(context, "idle_seconds", 0.0) or 0.0) >= settings.away_after_seconds:
            return "away from the desk"
        last = float(self._state.get("last_line_at") or 0.0)
        if last and self.clock() - last < settings.min_gap_minutes * 60:
            return "too soon after the last line"
        recent = [t for t in (self._state.get("recent_lines") or [])
                  if self.clock() - float(t) < 3600]
        if len(recent) >= settings.max_per_hour:
            return "hourly cap"
        return None

    def _trigger(self, context, memory_hint: str) -> Optional[str]:
        mode = self.settings.mode
        session = float(getattr(context, "session_minutes", 0.0) or 0.0)
        threshold = (self.settings.rarely_after_minutes if mode == "rarely"
                     else self.settings.normal_after_minutes)
        if session >= threshold and getattr(context, "app", ""):
            return "long_focus"
        title = str(getattr(context, "title", "") or "").lower()
        if memory_hint and title and any(word in title for word in memory_hint.lower().split()[:3]):
            return "project_recall"
        previous_idle = self._last_idle
        idle = float(getattr(context, "idle_seconds", 0.0) or 0.0)
        if previous_idle >= self.settings.back_after_seconds and idle < 60 and mode == "normal":
            return "back_again"
        return None

    def _pick(self, trigger: str) -> Optional[dict[str, str]]:
        options = list(OPENINGS.get(trigger) or ())
        if not options:
            return None
        used = set(self._state.get("used") or [])
        fresh = [option for option in options if option["id"] not in used]
        pool = fresh or options          # once every phrasing is spent, allow them again
        return self.rng.choice(pool)
