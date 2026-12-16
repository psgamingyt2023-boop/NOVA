"""The voice check: three real moments, and only marks that can be seen."""
from app.core import voice_check


def test_the_three_moments_are_the_ones_he_keeps_hitting():
    keys = [key for key, _label, _line in voice_check.MOMENTS]
    assert keys == ["status", "greeting", "signoff"]
    lines = [line for _key, _label, line in voice_check.MOMENTS]
    assert "what's left?" in lines
    assert "hey nova" in lines
    assert any("good night" in line for line in lines)


def test_a_clean_signoff_passes():
    reply = "Sleep well, sir. I'll keep the build going while you're out."
    assert voice_check.check_reply("signoff", reply) == []


def test_a_signoff_with_no_closing_line_is_flagged():
    flags = voice_check.check_reply("signoff", "Build 0.16.0 is published.")
    assert any("closing line" in flag for flag in flags)


def test_the_phrase_he_named_is_flagged():
    flags = voice_check.check_reply("status", "Done. Let me know if you need anything else.")
    assert any("let me know if you need anything else" in flag for flag in flags)


def test_two_questions_in_one_turn_is_flagged():
    flags = voice_check.check_reply("status", "Undo is in. Want the installer? Or later?")
    assert any("more than one question" in flag for flag in flags)


def test_an_empty_answer_is_flagged_rather_than_shown_as_clean():
    assert voice_check.check_reply("greeting", "   ") == ["came back empty"]


def test_the_run_asks_all_three_with_the_real_prompt():
    asked = []

    def builder(line):
        return "PROMPT for " + line

    def ask(prompt):
        asked.append(prompt)
        return {"PROMPT for what's left?": "Two items left, sir.",
                "PROMPT for hey nova": "Morning, sir. What are we doing?",
                "PROMPT for good night, i'm off to sleep": "Sleep well, sir."}.get(
                    prompt, "ok")

    results = voice_check.run(builder, ask)
    assert [row.key for row in results] == ["status", "greeting", "signoff"]
    assert all(row.reply and not row.error for row in results)
    assert asked[0] == "PROMPT for what's left?"


def test_a_model_that_is_not_there_is_reported_plainly():
    def builder(line):
        return line

    def ask(prompt):
        raise RuntimeError("No provider is configured")

    results = voice_check.run(builder, ask)
    assert all(row.error for row in results)
    assert "No model answered" in results[0].error
    assert "could not be asked" in voice_check.summary(results)


def test_the_summary_names_what_needs_a_look():
    good = voice_check.VoiceCheckResult("status", "A status question", "what's left?",
                                        reply="Two items left, sir.")
    flat = voice_check.VoiceCheckResult("signoff", "Going to bed", "good night",
                                        reply="Build is published.")
    flat.flags = voice_check.check_reply("signoff", flat.reply)
    assert "going to bed" in voice_check.summary([good, flat])
    assert voice_check.summary([good]) == "All three came back clean."


def test_the_dialog_shows_his_line_and_the_reply():
    from PySide6.QtWidgets import QApplication

    from app.ui.voice_check_dialog import VoiceCheckDialog

    app = QApplication.instance() or QApplication([])
    dialog = VoiceCheckDialog(lambda line: "prompt " + line, lambda prompt: "unused")
    try:
        result = voice_check.VoiceCheckResult(
            "signoff", "Going to bed", "good night, i'm off to sleep",
            reply="Build 0.16.0 is published.")
        result.flags = voice_check.check_reply("signoff", result.reply)
        dialog.show_result(result)
        row = dialog.labels["signoff"]
        assert "Sleep" not in row["reply"].text()
        assert "NOVA: Build 0.16.0 is published." in row["reply"].text()
        assert "closing line" in row["verdict"].text()
        dialog.finish([result])
        assert "going to bed" in dialog.footer.text()
        assert dialog.retry_button.isVisibleTo(dialog) is True
    finally:
        dialog.deleteLater()
        app.processEvents()


def test_the_settings_page_has_the_check_button():
    from tests.test_ui_render import _open_window

    app, window = _open_window()
    try:
        assert window.voice_check_button.text() == "Check the voice"
        assert "three things" in window.voice_check_button.toolTip()
    finally:
        window.close()
        app.processEvents()
