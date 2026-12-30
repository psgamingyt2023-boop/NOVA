"""Web, mail and calendar: read only, each through its own gate."""

from __future__ import annotations

from pathlib import Path

import pytest

from ultron.autonomy import AutonomySettings
from ultron.autonomy.sources import SourceGate, SourceRefused


@pytest.fixture()
def gate(tmp_path: Path) -> SourceGate:
    settings = AutonomySettings(tmp_path / "autonomy")
    settings.set_by_user(enabled=True, mode="allowed", folders=[str(tmp_path)])
    return SourceGate(settings)


def test_the_switch_off_stops_every_source(tmp_path: Path) -> None:
    settings = AutonomySettings(tmp_path / "autonomy")
    gate = SourceGate(settings)
    with pytest.raises(SourceRefused, match="switch is off"):
        gate.read_url("https://example.com")
    with pytest.raises(SourceRefused, match="switch is off"):
        gate.read_mail(lambda: [{"subject": "hi"}])
    with pytest.raises(SourceRefused, match="switch is off"):
        gate.read_calendar(lambda: [{"summary": "dentist"}])


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000/admin",
        "http://127.0.0.1/secrets",
        "http://192.168.1.1/router",
        "http://169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
        "https://user:pass@example.com/",
    ],
)
def test_a_web_read_that_should_never_happen_is_refused(gate: SourceGate, url: str) -> None:
    with pytest.raises(SourceRefused):
        gate.read_url(url)


def test_a_public_page_is_read_and_logged(gate: SourceGate, monkeypatch) -> None:
    import httpx

    def fake_get(url, timeout=None, follow_redirects=None):
        request = httpx.Request("GET", url)
        return httpx.Response(200, request=request, text="a public page about for loops")

    monkeypatch.setattr(httpx, "get", fake_get)
    result = gate.read_url("https://example.com/loops")
    assert result.ok is True
    assert "for loops" in result.text
    rows = [row for row in gate.log.entries() if row["kind"] == "read"]
    assert rows and "example.com" in rows[0]["summary"]


def test_mail_reading_never_sends_or_deletes(gate: SourceGate) -> None:
    messages = [{"id": "1", "subject": "rent"}, {"id": "2", "subject": "bank"}]
    result = gate.read_mail(lambda: messages)
    assert result.ok is True
    assert len(result.items or []) == 2
    # Nothing in the gate can send, delete or archive: those live in the outward gate.
    assert not hasattr(gate, "send_mail")
    assert not hasattr(gate, "delete_mail")


def test_calendar_reading_never_changes_an_event(gate: SourceGate) -> None:
    result = gate.read_calendar(lambda: [{"id": "e1", "summary": "dentist"}])
    assert result.ok is True
    assert not hasattr(gate, "accept_event")
    assert not hasattr(gate, "decline_event")


def test_ask_first_needs_a_card_for_a_web_read(tmp_path: Path, monkeypatch) -> None:
    import httpx

    settings = AutonomySettings(tmp_path / "autonomy")
    settings.set_by_user(enabled=True, mode="ask", folders=[str(tmp_path)])
    gate = SourceGate(settings)

    called = {"n": 0}

    def fake_get(url, timeout=None, follow_redirects=None):
        called["n"] += 1
        request = httpx.Request("GET", url)
        return httpx.Response(200, request=request, text="page")

    monkeypatch.setattr(httpx, "get", fake_get)
    with pytest.raises(SourceRefused, match="needs his approval"):
        gate.read_url("https://example.com")
    assert called["n"] == 0, "no request may be made before the card"

    card = gate.approvals.ask("read", "https://example.com", summary="read this page")
    gate.approvals.decide(card["id"], "allow")
    assert gate.read_url("https://example.com", approval_id=card["id"]).ok is True
