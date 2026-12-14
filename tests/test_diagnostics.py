"""Diagnostics: every live path says pass, or says the exact thing to do."""
from app.core import health
from app.core.health import Check


class _Frame:
    width = 1920
    height = 1080


def _status(**overrides):
    base = {
        "groq_configured": False, "gemini_configured": False,
        "openrouter_configured": False,
        "local_llama_enabled": False, "local_llama_available": False,
    }
    base.update(overrides)
    return base


def test_a_connected_provider_that_answers_is_a_pass():
    check = health.check_named_provider("Groq key", True, ("Groq", True, "answered in 0.4s"))
    assert check.ok
    assert "answered" in check.detail


def test_a_connected_provider_that_fails_says_what_to_do():
    check = health.check_named_provider("Groq key", True, ("Groq", False, "HTTP 401: bad key"))
    assert not check.ok
    assert "401" in check.detail
    assert "Settings" in check.action


def test_an_unused_provider_is_not_red_when_another_one_works():
    check = health.check_named_provider("Groq key", False, None, alternative_ok=True)
    assert check.ok
    assert "another provider" in check.detail


def test_with_no_provider_at_all_the_row_is_red_and_names_the_free_key():
    check = health.check_named_provider(
        "Groq key", False, None, alternative_ok=False,
        add_action="Add a free Groq key in Settings, no card needed.")
    assert not check.ok
    assert "free Groq key" in check.action
    assert check.line.startswith("FIX  Groq key: ")
    assert check.line.endswith("no card needed.")


def test_the_vision_row_tracks_the_key_that_can_see_images():
    assert health.check_vision_key("gemini").ok
    missing = health.check_vision_key("")
    assert not missing.ok
    assert "Gemini" in missing.action


def test_screen_capture_passes_when_a_frame_comes_back():
    check = health.check_screen_capture(lambda: _Frame())
    assert check.ok
    assert "1920x1080" in check.detail


def test_screen_capture_says_why_it_could_not_look():
    def boom():
        raise OSError("no display")

    check = health.check_screen_capture(boom)
    assert not check.ok
    assert "no display" in check.detail
    assert check.action


def test_pc_control_reports_the_desktop_it_can_reach():
    check = health.check_pc_control(lambda: (True, "Mouse and keyboard are reachable."))
    assert check.ok
    broken = health.check_pc_control(lambda: (_ for _ in ()).throw(ImportError("pyautogui")))
    assert not broken.ok
    assert "Settings" in broken.action


def test_no_calendar_says_exactly_how_to_connect_one():
    check = health.check_calendar("")
    assert not check.ok
    assert "/brief source" in check.action


def test_a_calendar_with_events_passes_and_an_empty_day_still_passes():
    with_events = health.check_calendar(
        "https://example.test/cal.ics",
        reader=lambda source: [{"summary": "Standup"}])
    assert with_events.ok
    assert "1 event" in with_events.detail
    quiet = health.check_calendar(
        "https://example.test/cal.ics", reader=lambda source: [])
    assert quiet.ok


def test_an_unreadable_calendar_is_red_with_the_next_step():
    check = health.check_calendar(
        "https://example.test/cal.ics",
        reader=lambda source: (_ for _ in ()).throw(OSError("404")))
    assert not check.ok
    assert "browser" in check.action


def test_voice_out_passes_on_the_offline_voice_alone():
    check = health.check_voice_out(voice_model=None, sapi_voices=["David"], elevenlabs=lambda: False)
    assert check.ok


def test_voice_out_notes_elevenlabs_when_it_is_configured():
    check = health.check_voice_out(voice_model=None, sapi_voices=["David"], elevenlabs=lambda: True)
    assert check.ok
    assert "ElevenLabs" in check.detail


def test_voice_out_falls_back_to_elevenlabs_when_there_is_no_local_voice():
    check = health.check_voice_out(voice_model=None, sapi_voices=[], elevenlabs=lambda: True)
    assert check.ok
    assert "cloud voice" in check.detail


def test_no_voice_at_all_is_red():
    check = health.check_voice_out(voice_model=None, sapi_voices=[], elevenlabs=lambda: False)
    assert not check.ok
    assert check.action


def test_every_requested_path_is_in_the_run():
    checks = health.run_diagnostics(
        status=_status(groq_configured=True, gemini_configured=True),
        provider_rows=[("Groq", True, "ok"), ("Gemini", True, "ok")],
        vision="gemini",
        capture=lambda: _Frame(),
        control=lambda: (True, "reachable"),
        calendar_source="feed.ics",
        calendar_reader=lambda source: [{"summary": "Standup"}],
        voice_model=None, sapi_voices=["David"], elevenlabs=lambda: False,
        phrase="hey nova", model_dir=None,
        memory_path=None, personal_path=None,
        microphone_probe=lambda: (True, "Opened: test mic"),
    )
    names = [check.name for check in checks]
    for expected in ("Groq key", "Google AI Studio key", "Screenshot reading",
                     "Microphone", "Wake word", "Screen capture", "PC control",
                     "Calendar feed", "Voice out"):
        assert expected in names, (expected, names)


def test_the_report_counts_and_lists_every_check():
    checks = [Check("One", True, "fine."), Check("Two", False, "broken.", "Do this.")]
    report = health.diagnostics_report(checks, version="9.9.9")
    assert "NOVA 9.9.9 diagnostics" in report
    assert "1 of 2 passed." in report
    assert "OK   One: fine." in report
    assert "FIX  Two: broken. Do this." in report
