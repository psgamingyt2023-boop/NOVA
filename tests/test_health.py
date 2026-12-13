"""The first-run panel: six questions, each with a green tick or a fix line."""
from app.core.health import (
    Check, check_key, check_memory, check_microphone, check_model,
    check_speakers, check_wake_phrase, run_checks,
)


def test_no_key_is_a_fix_line_that_says_what_to_do():
    check = check_key({})
    assert check.ok is False
    assert "free Groq key" in check.line
    assert check.line.startswith("FIX")


def test_a_configured_key_is_green():
    assert check_key({"groq_configured": True}).ok is True
    assert check_key({"local_llama_enabled": True, "local_llama_available": True}).ok is True


def test_a_rejected_key_is_reported_as_rejected():
    check = check_model(lambda: (False, "Groq rejected the key. Check it in Settings."))
    assert check.ok is False
    assert "rejected" in check.line


def test_a_ping_that_raises_is_still_one_sentence():
    def boom():
        raise RuntimeError("socket closed")

    check = check_model(boom)
    assert check.ok is False
    assert "socket closed" in check.detail


def test_a_good_ping_reports_the_latency():
    check = check_model(lambda: (True, "Groq answered in 0.4s."))
    assert check.ok is True
    assert "0.4s" in check.line


def test_microphone_absence_is_a_fix_line(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "sounddevice":
            raise ImportError("no audio libraries")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    check = check_microphone()
    assert check.ok is False
    assert "No microphone" in check.line


def test_a_blocked_microphone_says_where_the_switch_is():
    def blocked():
        raise RuntimeError("permission denied")

    check = check_microphone(probe=blocked)
    assert check.ok is False
    assert "Privacy" in check.action


def test_no_voice_means_text_only_and_says_so():
    check = check_speakers(voice_model=None, sapi_voices=[])
    assert check.ok is False
    assert "only write" in check.line


def test_bundled_voice_counts_as_speakers(tmp_path):
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"x")
    assert check_speakers(voice_model=str(model)).ok is True


def test_a_wake_phrase_without_the_model_is_not_green(tmp_path):
    check = check_wake_phrase("hey nova", str(tmp_path / "missing"))
    assert check.ok is False
    assert "speech model is not installed" in check.line
    (tmp_path / "am").mkdir()
    assert check_wake_phrase("hey nova", str(tmp_path)).ok is True


def test_memory_write_and_read(tmp_path):
    assert check_memory(tmp_path / "memory.sqlite3").ok is True
    broken = tmp_path / "personal.sqlite3"
    broken.write_bytes(b"not a database" * 40)
    check = check_memory(tmp_path / "memory.sqlite3", broken)
    assert check.ok is False
    assert "unreadable" in check.line


def test_every_check_has_a_name_and_a_line(tmp_path):
    checks = run_checks(
        status={"groq_configured": True},
        ping=lambda: (True, "Groq answered in 0.4s."),
        voice_model=None,
        sapi_voices=[],
        phrase="hey nova",
        model_dir=None,
        memory_path=str(tmp_path / "memory.sqlite3"),
        personal_path=str(tmp_path / "personal.sqlite3"),
    )
    assert len(checks) >= 6
    assert all(isinstance(item, Check) for item in checks)
    assert all(item.name and item.line for item in checks)
    broken = {item.name for item in checks if not item.ok}
    # No bundled voice and no offline speech model on a test machine, so those
    # two must be reported. The microphone depends on the host and may be either.
    assert {"Speakers", "Wake word"} <= broken
    assert broken <= {"Speakers", "Wake word", "Microphone"}
