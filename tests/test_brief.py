"""The morning brief: what it says, and when it says nothing."""
from datetime import datetime, date

from app.core.brief import build_morning_brief, parse_ics, read_calendar

ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
SUMMARY:Standup
DTSTART:20261214T093000
LOCATION:Room 2
END:VEVENT
BEGIN:VEVENT
SUMMARY:Dentist
DTSTART:20261214T160000
END:VEVENT
BEGIN:VEVENT
SUMMARY:Old thing
DTSTART:20261210T100000
END:VEVENT
END:VCALENDAR
"""


def test_events_are_parsed_with_time_and_location():
    events = parse_ics(ICS)
    assert [event["summary"] for event in events] == ["Standup", "Dentist", "Old thing"]
    assert events[0]["start"] == datetime(2026, 12, 14, 9, 30)
    assert events[0]["location"] == "Room 2"


def test_only_todays_events_come_back(tmp_path):
    path = tmp_path / "calendar.ics"
    path.write_text(ICS, encoding="utf-8")
    events = read_calendar(str(path), day=date(2026, 12, 14))
    assert [event["summary"] for event in events] == ["Standup", "Dentist"]


def test_a_missing_source_is_simply_no_events(tmp_path):
    assert read_calendar(str(tmp_path / "nothing.ics")) == []
    assert read_calendar("") == []


def test_the_brief_lists_the_day_and_what_is_open():
    events = [{"summary": "Standup", "start": datetime(2026, 12, 14, 9, 30),
               "all_day": False, "location": ""}]
    threads = [{"content": "finish the installer check"}]
    text = build_morning_brief(events=events, threads=threads,
                               now=datetime(2026, 12, 14, 8, 0))
    assert "Morning, Sir." in text
    assert "09:30 · Standup" in text
    assert "installer check" in text


def test_what_nova_did_overnight_is_counted():
    actions = [
        {"time": "2026-12-14T02:00:00", "action": "open_app", "target": "notepad.exe",
         "decision": "allow"},
        {"time": "2026-12-13T10:00:00", "action": "old_thing", "decision": "allow"},
    ]
    text = build_morning_brief(actions=actions, now=datetime(2026, 12, 14, 8, 0))
    assert "While you were away I did 1 thing" in text
    assert "notepad.exe" in text
    assert "old thing" not in text


def test_nothing_at_all_means_no_message():
    assert build_morning_brief(now=datetime(2026, 12, 14, 8, 0)) == ""


def test_an_empty_calendar_alone_is_not_a_reason_to_stay_silent():
    text = build_morning_brief(threads=[{"content": "study for the exam"}],
                               now=datetime(2026, 12, 14, 8, 0))
    assert "Nothing on the calendar today." in text
    assert "study for the exam" in text
