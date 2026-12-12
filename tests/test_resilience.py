"""Every failure has to come out as one true sentence, not a traceback."""
from app.core.resilience import (
    MAX_REPLY_CHARS, clip_text, explain_audio_error, friendly_provider_error,
    summarize_failures,
)


def test_a_normal_reply_is_untouched():
    assert clip_text("Sab theek hai, sir.") == "Sab theek hai, sir."


def test_a_huge_reply_is_cut_at_a_word_and_says_so():
    huge = ("word " * 6000).strip()
    clipped = clip_text(huge)
    assert len(clipped) < MAX_REPLY_CHARS + 100
    assert clipped.endswith("(cut here, it was longer)")
    assert "word" in clipped


def test_failures_are_summarised_not_dumped():
    failures = ["groq (a): 429", "groq (b): 429", "gemini (c): 503", "openrouter (d): 401"]
    summary = summarize_failures(failures, limit=2)
    assert "groq (a)" in summary and "groq (b)" in summary
    assert "and 2 more attempts" in summary
    assert "gemini (c)" not in summary


def test_no_failure_reason_still_says_something():
    assert summarize_failures([]) == "No AI engine answered."


def test_audio_errors_are_translated_into_what_to_do():
    assert "Privacy" in explain_audio_error("PortAudioError: permission denied")
    assert "No microphone" in explain_audio_error("No Default Input Device Available")
    assert "Another app" in explain_audio_error("Device unavailable")
    assert explain_audio_error("something odd") == "something odd"


def test_provider_errors_are_friendly():
    assert "free Groq key" in friendly_provider_error("No AI engine configured.")
    assert "rate limited" in friendly_provider_error("Free-tier rate limit hit (HTTP 429).")
    assert "refused" in friendly_provider_error("That API key was rejected (HTTP 401).")
    assert "internet" in friendly_provider_error("NOVA could not reach the model provider: timed out")


def test_a_huge_tool_output_is_clipped_with_a_note():
    from app.brain.orchestrator import NOVABrain
    from app.core.resilience import MAX_TOOL_OUTPUT_CHARS
    from app.brain.contracts import ToolCall

    call = ToolCall(call_id="c1", name="read_log", arguments={})
    payload = NOVABrain._tool_result(call, "x" * 50_000)
    assert len(payload["content"]) < MAX_TOOL_OUTPUT_CHARS + 100
    assert "tool output cut here" in payload["content"]


def test_no_speakers_is_one_sentence():
    from app.core.resilience import friendly_speech_error

    assert "No speakers" in friendly_speech_error("No audio output device found")
    assert "blocking audio" in friendly_speech_error("Permission denied")
    assert "bundled voice" in friendly_speech_error("No supported male Windows speech voice is installed.")
