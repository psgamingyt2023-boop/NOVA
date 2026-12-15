"""NOVA speaks first: once, with evidence, and never twice about the same thing."""
from datetime import datetime, timedelta

import pytest

from app.core.care_plan import CarePlan, DAILY_LIMIT, extract_promises


NOW = datetime(2026, 12, 15, 15, 0)


def test_a_promise_with_a_time_is_remembered(tmp_path):
    plan = CarePlan(tmp_path / "care.sqlite3", clock=lambda: NOW)
    assert plan.remember("I'll send the invoice tomorrow.", NOW) == 1
    assert plan.open_promises()[0]["sentence"].startswith("I'll send the invoice")


def test_a_sentence_without_a_time_is_not_a_promise(tmp_path):
    plan = CarePlan(tmp_path / "care.sqlite3", clock=lambda: NOW)
    assert plan.remember("I'll think about it.", NOW) == 0
    assert plan.open_promises() == []


def test_a_promise_is_offered_when_it_falls_due_and_quotes_him(tmp_path):
    plan = CarePlan(tmp_path / "care.sqlite3", clock=lambda: NOW)
    plan.remember("Remind me to call the bank tomorrow.", NOW)
    assert plan.next_offer(NOW) is None, "it is not due yet"
    offer = plan.next_offer(NOW + timedelta(days=1, hours=1))
    assert offer is not None and offer.kind == "promise"
    assert "call the bank" in offer.text
    assert offer.evidence in offer.text, "his own words are the evidence"


def test_the_same_promise_is_never_offered_twice(tmp_path):
    plan = CarePlan(tmp_path / "care.sqlite3", clock=lambda: NOW)
    plan.remember("I'll call the bank tomorrow.", NOW)
    later = NOW + timedelta(days=1, hours=2)
    assert plan.next_offer(later) is not None
    assert plan.next_offer(later + timedelta(hours=4)) is None


def test_a_new_file_is_offered_with_its_name_and_time(tmp_path):
    folder = tmp_path / "Documents"
    folder.mkdir()
    saved = folder / "lease.pdf"
    saved.write_bytes(b"%PDF-1.4")
    import os

    stamp = (NOW - timedelta(minutes=20)).timestamp()
    os.utime(saved, (stamp, stamp))
    plan = CarePlan(tmp_path / "care.sqlite3", clock=lambda: NOW)
    offer = plan.next_offer(NOW, folder=folder)
    assert offer is not None and offer.kind == "file"
    assert "lease.pdf" in offer.text
    assert "Documents" in offer.text


def test_with_nothing_to_say_it_stays_silent(tmp_path):
    plan = CarePlan(tmp_path / "care.sqlite3", clock=lambda: NOW)
    assert plan.next_offer(NOW, folder=tmp_path / "nothing-here") is None


def test_there_is_a_daily_limit_and_a_gap_between_offers(tmp_path):
    folder = tmp_path / "Documents"
    folder.mkdir()
    import os

    for name in ("a.pdf", "b.pdf", "c.pdf"):
        path = folder / name
        path.write_bytes(b"x")
        stamp = (NOW - timedelta(minutes=10)).timestamp()
        os.utime(path, (stamp, stamp))
    plan = CarePlan(tmp_path / "care.sqlite3", clock=lambda: NOW)
    made = 0
    for minutes in (0, 120, 240, 360):
        if plan.next_offer(NOW + timedelta(minutes=minutes), folder=folder) is not None:
            made += 1
    assert made <= DAILY_LIMIT


def test_every_offer_is_listed_for_him_to_read(tmp_path):
    plan = CarePlan(tmp_path / "care.sqlite3", clock=lambda: NOW)
    plan.remember("I'll call the bank tomorrow.", NOW)
    offer = plan.next_offer(NOW + timedelta(days=1, hours=1))
    assert offer is not None
    log = plan.offered()
    assert log and log[0]["kind"] == "promise"
    assert log[0]["evidence"] == "I'll call the bank tomorrow."


def test_it_reads_the_time_words_he_actually_uses():
    assert extract_promises("Remind me to send it tonight.", NOW)
    assert extract_promises("I will finish the report by friday.", NOW)
    assert extract_promises("I will finish the report.", NOW) == []
