# NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
"""Opening a site says what it saw, not what it asked for."""

from __future__ import annotations

from ultron.server import pc_control


def test_a_visible_tab_is_reported_as_opened(monkeypatch):
    monkeypatch.setattr(pc_control, "_showing", lambda site: True)
    said = pc_control._opened_website("github.com", "github.com", {1: "Desktop"})
    assert said == "Opened github.com."


def test_nothing_visible_is_said_plainly(monkeypatch):
    monkeypatch.setattr(pc_control, "_showing", lambda site: False)
    monkeypatch.setattr(pc_control, "_OPEN_WAIT_S", 0.0)
    said = pc_control._opened_website("github.com", "github.com", {1: "Desktop"})
    assert "can't see it open" in said
    assert "rather than assuming" in said


def test_a_machine_that_cannot_be_checked_keeps_the_old_answer():
    assert pc_control._opened_website("github.com", "github.com", {}) == "Opened github.com."
