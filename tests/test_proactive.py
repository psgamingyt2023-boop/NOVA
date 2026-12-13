"""Proactive lines need a reason, a moment that allows them, and a way out."""
import json
from datetime import datetime

from app.core.proactive import ProactiveEngine, ProactiveSettings, in_quiet_hours
from app.platform.activity_context import ActivityContext


class Clock:
    def __init__(self, start=1_000_000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, minutes):
        self.now += minutes * 60
        return self


def context(**overrides):
    base = dict(app="Code", title="main.py - NOVA", idle_seconds=5.0,
                session_minutes=200.0, hour=14, minute=0)
    base.update(overrides)
    return ActivityContext(**base)


def engine(tmp_path, clock, **settings):
    options = dict(mode="rarely")
    options.update(settings)
    return ProactiveEngine(ProactiveSettings(**options),
                           state_path=tmp_path / "proactive.json", clock=clock)


def test_default_mode_is_rarely():
    assert ProactiveSettings().mode == "rarely"


def test_off_never_speaks(tmp_path):
    clock = Clock()
    assert engine(tmp_path, clock, mode="off").consider(context()) is None


def test_rarely_needs_a_long_stretch_and_normal_needs_less(tmp_path):
    clock = Clock()
    rarely = engine(tmp_path / "a", clock)
    assert rarely.consider(context(session_minutes=100)) is None
    assert rarely.consider(context(session_minutes=200)) is not None

    normal = engine(tmp_path / "b", Clock(), mode="normal")
    assert normal.consider(context(session_minutes=100)) is not None


def test_quiet_hours_wrap_midnight():
    settings = ProactiveSettings(quiet_start_hour=22, quiet_end_hour=8)
    assert in_quiet_hours(settings, 23)
    assert in_quiet_hours(settings, 3)
    assert in_quiet_hours(settings, 7)
    assert not in_quiet_hours(settings, 14)


def test_quiet_hours_silence_the_engine(tmp_path):
    clock = Clock()
    quiet = engine(tmp_path, clock)
    assert quiet.consider(context(), now=datetime(2026, 12, 12, 23, 30)) is None


def test_a_call_or_a_full_screen_app_silences_it(tmp_path):
    clock = Clock()
    pro = engine(tmp_path, clock)
    assert pro.consider(context(on_call=True)) is None
    assert pro.consider(context(fullscreen=True)) is None


def test_being_away_from_the_desk_silences_it(tmp_path):
    clock = Clock()
    assert engine(tmp_path, clock).consider(context(idle_seconds=1800)) is None


def test_a_minimum_gap_between_lines(tmp_path):
    clock = Clock()
    pro = engine(tmp_path, clock, min_gap_minutes=45, max_per_hour=5)
    assert pro.consider(context()) is not None
    clock.advance(10)
    assert pro.consider(context()) is None, "spoke again too soon"
    clock.advance(40)
    assert pro.consider(context()) is not None


def test_rarely_speaks_at_most_once_an_hour(tmp_path):
    clock = Clock()
    pro = engine(tmp_path, clock)          # defaults: 45 minute gap, one line an hour
    assert pro.consider(context()) is not None
    clock.advance(50)
    assert pro.consider(context()) is None, "the hourly cap must win"
    clock.advance(15)
    assert pro.consider(context()) is not None


def test_an_hourly_cap(tmp_path):
    clock = Clock()
    pro = engine(tmp_path, clock, min_gap_minutes=1, max_per_hour=1)
    assert pro.consider(context()) is not None
    clock.advance(5)
    assert pro.consider(context()) is None


def test_the_same_opening_is_not_repeated(tmp_path):
    clock = Clock()
    pro = engine(tmp_path, clock, min_gap_minutes=1, max_per_hour=10)
    first = pro.consider(context())
    clock.advance(2)
    second = pro.consider(context())
    assert first and second and first["id"] != second["id"]


def test_snooze_then_resume(tmp_path):
    clock = Clock()
    pro = engine(tmp_path, clock)
    pro.snooze(60)
    assert pro.consider(context()) is None
    clock.advance(61)
    assert pro.consider(context()) is not None


def test_silence_is_permanent_until_asked(tmp_path):
    clock = Clock()
    pro = engine(tmp_path, clock)
    pro.silence()
    assert pro.consider(context()) is None
    stored = json.loads((tmp_path / "proactive.json").read_text(encoding="utf-8"))
    assert stored["mode"] == "off"


def test_memory_gives_a_reason_to_speak_about_a_project(tmp_path):
    clock = Clock()
    pro = engine(tmp_path / "m", clock)
    line = pro.consider(context(title="timetable app - Visual Studio Code",
                                session_minutes=5),
                        memory_hint="timetable app")
    assert line is not None and line["trigger"] == "project_recall"
    assert "timetable" in line["text"].lower()


def test_returning_after_a_break_is_considered(tmp_path):
    clock = Clock()
    pro = engine(tmp_path / "n", clock, mode="normal", min_gap_minutes=1)
    pro.consider(context(idle_seconds=1200, session_minutes=5))
    clock.advance(30)
    line = pro.consider(context(idle_seconds=5, session_minutes=35))
    assert line is None or line["trigger"] in ("long_focus", "back_again")


def test_no_reason_means_no_line(tmp_path):
    clock = Clock()
    pro = engine(tmp_path / "q", clock, mode="normal")
    assert pro.consider(context(session_minutes=10, title="", app="")) is None


def test_state_survives_a_restart(tmp_path):
    clock = Clock()
    first = engine(tmp_path / "s", clock)
    line = first.consider(context())
    again = engine(tmp_path / "s", clock)
    clock.advance(120)
    second = again.consider(context())
    assert line and second and line["id"] != second["id"]


def test_every_line_is_audited(tmp_path):
    from app.core.audit_log import AuditLog

    clock = Clock()
    audit = AuditLog(tmp_path / "audit")
    pro = ProactiveEngine(ProactiveSettings(mode="normal"),
                          state_path=tmp_path / "p.json", clock=clock, audit=audit)
    pro.consider(context())
    text = audit.path.read_text(encoding="utf-8")
    assert "proactive_line" in text and "auto" in text
