"""Every permission NOVA needs is named, probed, and honestly summarised."""
import pytest

from app.core import permissions as perms


def fake(**statuses):
    """A probe table where each capability reports a fixed answer."""
    table = {}
    for key in ("microphone", "screen", "input", "files", "notifications",
                "startup", "network"):
        status = statuses.get(key, perms.ON)
        table[key] = (lambda s=status: (s, "probe said " + s))
    return table


def test_every_capability_has_a_plain_sentence_and_a_page_or_a_reason():
    for capability in perms.CAPABILITIES:
        assert capability.why.endswith(".")
        assert capability.breaks.endswith(".")
        # A row either links to a real Windows page or says NOVA itself can do it.
        assert capability.link.startswith("ms-settings:") or capability.fix_in_app


def test_the_deep_links_are_the_documented_windows_pages():
    links = {capability.key: capability.link for capability in perms.CAPABILITIES}
    assert links["microphone"] == "ms-settings:privacy-microphone"
    assert links["screen"] == "ms-settings:privacy-graphicscaptureprogrammatic"
    assert links["notifications"] == "ms-settings:privacy-notifications"
    assert links["network"] == "ms-settings:network-status"
    # Keyboard and mouse have no Windows privacy page; the row must not pretend.
    assert links["input"] == ""


def test_status_comes_from_the_probe_not_from_an_assumption():
    states = perms.check_all(fake(microphone=perms.OFF, screen=perms.UNKNOWN))
    by_key = {state.capability.key: state for state in states}
    assert by_key["microphone"].status == perms.OFF
    assert by_key["microphone"].ok is False
    assert by_key["screen"].status == perms.UNKNOWN
    assert by_key["files"].status == perms.ON
    assert by_key["files"].ok is True


def test_a_probe_that_raises_is_reported_as_unchecked_not_as_fine():
    def explode():
        raise RuntimeError("driver on fire")

    states = perms.check_all({"microphone": explode})
    microphone = states[0]
    assert microphone.status == perms.UNKNOWN
    assert "RuntimeError" in microphone.detail


def test_the_summary_names_what_is_off_and_what_will_not_work():
    states = perms.check_all(fake(microphone=perms.OFF, input=perms.OFF))
    text = perms.summary(states)
    assert "Still off: Microphone, Keyboard and mouse control." in text
    assert "The wake word and every spoken command stay dead." in text
    assert "it cannot act on the PC" in text
    assert "On: " in text


def test_when_nothing_is_off_the_summary_says_so():
    text = perms.summary(perms.check_all(fake()))
    assert "Nothing is blocked" in text
    assert "Still off" not in text


def test_the_first_missing_capability_is_the_one_to_fix_next():
    states = perms.check_all(fake(screen=perms.OFF, startup=perms.OFF))
    assert perms.first_missing(states).capability.key == "screen"
    assert perms.first_missing(perms.check_all(fake())) is None


def test_a_not_applicable_capability_is_not_counted_as_blocked():
    states = perms.check_all(fake(network=perms.NOT_APPLICABLE))
    text = perms.summary(states)
    assert "Still off" not in text
    assert perms.first_missing(states) is None


def test_the_real_probes_never_raise_on_this_machine():
    # The probes run for real here; whatever they answer, they must not explode.
    states = perms.check_all()
    assert len(states) == len(perms.CAPABILITIES)
    for state in states:
        assert state.status in (perms.ON, perms.OFF, perms.UNKNOWN, perms.NOT_APPLICABLE)
