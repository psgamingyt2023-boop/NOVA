"""Mail and calendar as real tools: real messages, real events, honest failures."""
from datetime import date, datetime, timedelta

import pytest

from app.brain.orchestrator import ToolRegistry
from app.core import mail_tools


EML = """From: Accounts <accounts@vendor.test>
To: Poorav <poorav@example.test>
Subject: Invoice 4471 for March
Date: Mon, 14 Dec 2026 10:00:00 +0530
Content-Type: text/plain; charset="utf-8"

Please find the invoice for March attached. Total 1200.
"""


@pytest.fixture()
def mail_dir(tmp_path, monkeypatch):
    home = tmp_path / "home"
    folder = home / "Mail"
    folder.mkdir(parents=True)
    (folder / "one.eml").write_text(EML, encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    return folder


def test_a_message_is_found_by_words_in_the_subject(mail_dir):
    text = mail_tools.search_mail(str(mail_dir), "invoice")
    assert "Invoice 4471 for March" in text
    assert "1 match" in text


def test_a_search_needs_every_word(mail_dir):
    assert "No message" in mail_tools.search_mail(str(mail_dir), "invoice marmalade")


def test_a_message_can_be_read_in_full(mail_dir):
    text = mail_tools.read_mail(str(mail_dir), 0)
    assert "From: Accounts" in text
    assert "Total 1200" in text


def test_a_missing_message_number_is_refused(mail_dir):
    with pytest.raises(mail_tools.MailToolError):
        mail_tools.read_mail(str(mail_dir), 9)


def test_the_calendar_tool_reads_the_configured_ics(tmp_path):
    ics = tmp_path / "calendar.ics"
    tomorrow = date.today() + timedelta(days=1)
    ics.write_text(
        "BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Dentist\nDTSTART:%sT100000\n"
        "LOCATION:Clinic\nEND:VEVENT\nEND:VCALENDAR\n" % tomorrow.strftime("%Y%m%d"),
        encoding="utf-8")
    text = mail_tools.read_calendar(str(ics), days=2)
    assert "Dentist" in text
    assert "10:00" in text
    assert "Clinic" in text


def test_an_empty_calendar_says_so(tmp_path):
    ics = tmp_path / "calendar.ics"
    ics.write_text("BEGIN:VCALENDAR\nEND:VCALENDAR\n", encoding="utf-8")
    assert "Nothing on the calendar" in mail_tools.read_calendar(str(ics), days=1)


def test_without_a_calendar_source_it_says_what_to_do():
    with pytest.raises(mail_tools.MailToolError) as error:
        mail_tools.read_calendar("")
    assert "Add an .ics file" in str(error.value)


def test_the_tools_are_only_offered_when_there_is_something_to_read(tmp_path, mail_dir):
    registry = ToolRegistry()
    assert mail_tools.register_mail_tools(registry, "") is False
    assert registry.get("search_mail") is None
    assert mail_tools.register_mail_tools(registry, str(mail_dir)) is True
    assert registry.get("search_mail") is not None
    calendar_registry = ToolRegistry()
    assert mail_tools.register_calendar_tool(calendar_registry, "") is False
    assert mail_tools.register_calendar_tool(calendar_registry, "/tmp/x.ics") is True


def test_a_mail_folder_outside_his_home_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    with pytest.raises(Exception):
        mail_tools.search_mail("/etc", "invoice")
