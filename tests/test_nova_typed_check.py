# NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
"""Typing says what actually happened, not what was attempted."""

from __future__ import annotations

from ultron.server.typing_check import did_land, landed_probe, typed_message


def test_a_field_that_shows_the_text_is_a_plain_success():
    assert typed_message("Notepad", True) == "Typed into Notepad."


def test_a_field_that_cannot_be_read_is_not_called_a_failure():
    # A browser's page body has no value to read; that is not evidence of a miss.
    assert typed_message("Edge", None) == "Typed into Edge."


def test_a_field_that_does_not_show_the_text_says_so():
    said = typed_message("Edge", False)
    assert "doesn't show the text" in said
    assert "check before sending" in said


def test_the_probe_is_the_first_non_empty_line_trimmed():
    assert landed_probe("\n\n  hello Poorav, how are you  \nsecond line") == "hello Poorav, how ar"
    assert landed_probe("   ") == ""
    assert landed_probe("") == ""


def test_did_land_reads_the_field():
    assert did_land("hello Poorav", "hello Poorav, how are you") is True
    assert did_land("hello", "") is False
    assert did_land("hello", None) is None
    assert did_land("", "anything") is None


def test_a_point_that_still_holds_the_same_control_is_fine():
    from ultron.server.typing_check import stale_target

    assert stale_target("Send", "Send") is None
    assert stale_target("Send", "  send ") is None


def test_a_point_that_now_holds_something_else_stops_the_click():
    from ultron.server.typing_check import stale_target

    said = stale_target("Send", "Delete account")
    assert said and "no longer where I saw it" in said
    assert "Delete account" in said


def test_an_unreadable_point_is_not_treated_as_a_change():
    from ultron.server.typing_check import stale_target

    assert stale_target("Send", None) is None
    assert stale_target("Send", "") is None
    assert stale_target("", "Anything") is None


def test_a_scroll_that_moved_nothing_says_so():
    from ultron.server.typing_check import scroll_message

    said = scroll_message("down", "Edge", False)
    assert "nothing moved" in said
    assert "Scrolled down in Edge" in said


def test_a_scroll_that_moved_is_reported_plainly():
    from ultron.server.typing_check import scroll_message

    assert scroll_message("down", "Edge", True) == "Scrolled down in Edge."
    assert scroll_message("up", "Notepad", None) == "Scrolled up in Notepad."
