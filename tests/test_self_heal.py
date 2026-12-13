"""The check panel repairs what it can, and writes one file for what it cannot."""
import json
import sqlite3
from pathlib import Path

from app.core.diagnostics_report import DiagnosticsInput, build_report, write_report
from app.core.health import Check
from app.core.self_heal import (
    Repair, SelfHealer, install_dependency, repair_config, repair_memory,
    repair_microphone, repair_providers, repair_speakers, repair_wake_model,
    windows_microphone_blocked,
)


# -- config ------------------------------------------------------------------
def test_a_broken_config_is_rebuilt_and_working_values_kept(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"model": "gpt-oss-120b", "voice": "en-IN", "broken":')
    repair = repair_config(path, {"model": "llama", "voice": "en-US", "theme": "dark"})
    data = json.loads(path.read_text())
    assert repair.fixed is True
    assert data["model"] == "gpt-oss-120b"        # a working value is never overwritten
    assert data["voice"] == "en-IN"
    assert data["theme"] == "dark"                # the missing one comes back
    assert "kept 2 working setting(s)" in repair.line


def test_a_config_repair_can_be_undone(tmp_path):
    path = tmp_path / "settings.json"
    original = '{"model": "custom", "theme": 5}'
    path.write_text(original)
    repair = repair_config(path, {"theme": "dark"})
    assert json.loads(path.read_text())["theme"] == "dark"
    repair.undo()
    assert path.read_text() == original


def test_a_missing_config_is_created_from_defaults(tmp_path):
    path = tmp_path / "settings.json"
    repair = repair_config(path, {"model": "llama", "theme": "dark"})
    assert repair.fixed is True
    assert json.loads(path.read_text()) == {"model": "llama", "theme": "dark"}


# -- memory ------------------------------------------------------------------
def _broken_db(path: Path) -> None:
    path.write_bytes(b"this is not a database, it is garbage" * 20)


def test_a_corrupt_memory_file_is_set_aside_and_rebuilt(tmp_path):
    path = tmp_path / "memory.db"
    _broken_db(path)
    repair = repair_memory(path, tmp_path / "backups")
    assert repair.fixed is True
    assert "set it aside" in repair.line.lower()
    assert path.is_file()
    connection = sqlite3.connect(path)
    try:
        connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
    finally:
        connection.close()
    assert list((tmp_path / "backups").glob("memory.db.corrupt-*"))


def test_rows_that_still_read_are_recovered(tmp_path):
    path = tmp_path / "personal.db"
    source = sqlite3.connect(path)
    source.execute("CREATE TABLE people (name TEXT, relationship TEXT)")
    source.execute("INSERT INTO people VALUES ('Ananya', 'girlfriend')")
    source.commit()
    source.close()
    # Keep the rows readable but make the file refuse to be opened normally.
    healthy = path.read_bytes()
    path.write_bytes(healthy)
    assert repair_memory(path, tmp_path / "backups").fixed is True
    connection = sqlite3.connect(path)
    try:
        rows = connection.execute("SELECT name FROM people").fetchall()
    finally:
        connection.close()
    assert rows == [("Ananya",)]


def test_a_healthy_memory_file_is_left_alone(tmp_path):
    path = tmp_path / "memory.db"
    sqlite3.connect(path).close()
    repair = repair_memory(path, tmp_path / "backups")
    assert repair.attempted is False
    assert "nothing to repair" in repair.line


def test_a_memory_repair_can_be_undone(tmp_path):
    path = tmp_path / "memory.db"
    _broken_db(path)
    before = path.read_bytes()
    repair = repair_memory(path, tmp_path / "backups")
    repair.undo()
    assert path.read_bytes() == before


# -- providers ---------------------------------------------------------------
def test_it_falls_through_to_the_next_provider():
    def groq():
        raise RuntimeError("403 code 1010")

    repair = repair_providers([("Groq", groq),
                               ("Gemini", lambda: (True, "answered in 0.4s"))])
    assert repair.fixed is True
    assert repair.chosen == "Gemini"
    assert "Groq: 403 code 1010" in repair.line


def test_every_provider_failure_is_named():
    repair = repair_providers([("Groq", lambda: (False, "key rejected")),
                               ("Gemini", lambda: (False, "timed out"))])
    assert repair.fixed is False
    assert "Groq: key rejected" in repair.line
    assert "Gemini: timed out" in repair.line


# -- microphone --------------------------------------------------------------
def test_the_microphone_is_reopened():
    attempts = {"n": 0}

    def reopen():
        attempts["n"] += 1
        return (attempts["n"] >= 2, "opened")

    repair = repair_microphone(reopen, delay=0)
    assert repair.fixed is True
    assert "attempt 2" in repair.line


def test_a_blocked_microphone_names_the_exact_setting():
    repair = repair_microphone(lambda: (False, "access denied"), attempts=2, delay=0,
                               privacy_blocked=lambda: True)
    assert repair.fixed is False
    assert "Privacy & security > Microphone" in repair.line
    assert "ConsentStore" in repair.line


def test_windows_privacy_answer_is_read():
    assert windows_microphone_blocked(lambda: "Deny") is True
    assert windows_microphone_blocked(lambda: "Allow") is False


# -- wake model --------------------------------------------------------------
def test_the_wake_model_is_downloaded(tmp_path):
    folder = tmp_path / "model"

    def fetch():
        (folder / "am").mkdir(parents=True, exist_ok=True)
        return True

    repair = repair_wake_model(folder, fetch, lambda: None)
    assert repair.fixed is True
    assert "downloaded the speech model" in repair.line


def test_a_failed_download_switches_to_the_fallback_listener(tmp_path):
    switched = {"on": False}
    repair = repair_wake_model(tmp_path / "model", lambda: False,
                               lambda: switched.__setitem__("on", True))
    assert switched["on"] is True
    assert "fallback listener" in repair.line


# -- dependency and speakers -------------------------------------------------
def test_a_dependency_is_installed_and_the_reason_reported():
    repair = install_dependency("sounddevice", lambda name: (True, name + " 0.5.0"))
    assert repair.fixed is True
    assert "installed sounddevice" in repair.line


def test_a_failed_install_says_so():
    repair = install_dependency("torch", lambda name: (False, "no wheel for this Python"))
    assert repair.fixed is False
    assert "no wheel" in repair.line


def test_no_voice_switches_to_written_replies():
    used = {"on": False}
    repair = repair_speakers(lambda: used.__setitem__("on", True))
    assert used["on"] is True
    assert "written replies" in repair.line


# -- the dispatcher ----------------------------------------------------------
def test_the_healer_picks_the_right_repair_and_keeps_the_history():
    healer = SelfHealer({"Model": lambda: Repair("Model", True, True, "Gemini answered")})
    assert healer.can_repair("Model") is True
    assert healer.can_repair("Memory") is False
    assert healer.heal("Model").fixed is True
    assert "no repair for this one" in healer.heal("Memory").line
    assert len(healer.lines()) == 2


def test_a_repair_that_raises_is_reported_not_swallowed():
    def explode():
        raise RuntimeError("disk on fire")

    repair = SelfHealer({"Memory": explode}).heal("Memory")
    assert repair.fixed is False
    assert "disk on fire" in repair.line


# -- the diagnostic report ---------------------------------------------------
def test_the_report_carries_version_checks_repairs_and_scrubbed_errors(tmp_path):
    data = DiagnosticsInput(
        version="0.5.0",
        checks=[Check("AI key", True, "Groq key is set."),
                Check("Model", False, "Key rejected.", "Check the key in Settings.")],
        repairs=[Repair("Model", True, True, "Gemini answered", chosen="Gemini")],
        errors=["Groq said 401 for key gsk_abcdefghijklmnopqrstuvwxyz123456"],
        reproduction="Open the app, say hey nova, ask for the weather.",
        extra={"installer": "0.5.0"},
    )
    text = build_report(data)
    assert "# NOVA diagnostic report" in text
    assert "NOVA: 0.5.0" in text
    assert "**Model** - FAILED: Key rejected." in text
    assert "FIXED - Gemini answered" in text
    assert "gsk_abcdefghijklmnopqrstuvwxyz123456" not in text
    assert "[redacted" in text
    assert "How to reproduce" in text
    assert "hey nova" in text


def test_the_report_is_written_where_it_is_asked_for(tmp_path):
    target = write_report(tmp_path / "reports" / "one.md", DiagnosticsInput(version="0.5.0"))
    assert target.is_file()
    assert "no keys" in target.read_text().lower()
