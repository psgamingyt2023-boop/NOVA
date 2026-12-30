"""The action log has to be true before autonomy can exist.

These call the log's own file methods, which are private on purpose: the public
door is AutonomyActions, and tests/test_floor_gate.py is what proves the floor
cannot be walked past.

These tests are the teeth behind docs/AUTONOMY_FLOOR.md: an action is only real
once it is in the log, undo restores what was there, and nothing unattended can
write to NOVA's own settings or its own record.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from ultron.autonomy.log import ActionLog, ActionLogError, UndoRefused


@pytest.fixture()
def log(tmp_path: Path) -> ActionLog:
    return ActionLog(tmp_path / "autonomy")


def test_write_over_a_file_is_undone_byte_for_byte(log: ActionLog, tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    target.write_text("the original sentence\n", encoding="utf-8")
    before = hashlib.sha256(target.read_bytes()).hexdigest()

    entry = log._write_text(target, "NOVA wrote over this\n")
    assert target.read_text(encoding="utf-8") == "NOVA wrote over this\n"

    log.undo(entry["id"])
    assert hashlib.sha256(target.read_bytes()).hexdigest() == before


def test_created_file_is_removed_on_undo(log: ActionLog, tmp_path: Path) -> None:
    target = tmp_path / "new-report.md"
    entry = log._write_text(target, "# hello\n")
    assert target.exists()
    log.undo(entry["id"])
    assert not target.exists()


def test_deleted_file_comes_back(log: ActionLog, tmp_path: Path) -> None:
    target = tmp_path / "keep.txt"
    target.write_text("important\n", encoding="utf-8")
    entry = log._delete_file(target)
    assert not target.exists()
    log.undo(entry["id"])
    assert target.read_text(encoding="utf-8") == "important\n"


def test_a_read_is_logged_and_is_not_undoable(log: ActionLog, tmp_path: Path) -> None:
    target = tmp_path / "readme.txt"
    target.write_text("read me\n", encoding="utf-8")

    assert log._read_text(target) == "read me\n"
    entry = log.last_entry
    assert entry is not None
    assert entry["kind"] == "read"
    assert entry["undo"]["kind"] == "none"
    assert log.entries()[0]["undoable"] is False

    with pytest.raises(UndoRefused):
        log.undo(entry["id"])


def test_it_cannot_write_its_own_settings_or_log(log: ActionLog) -> None:
    for target in (log.base / "settings.json", log.path):
        with pytest.raises(ActionLogError):
            log._write_text(target, "{}")


def test_undo_is_appended_not_rewritten(log: ActionLog, tmp_path: Path) -> None:
    entry = log._write_text(tmp_path / "a.txt", "one\n")
    log.undo(entry["id"])
    rows = log.rows()
    assert [row["type"] for row in rows] == ["action", "undo"]
    assert rows[1]["of"] == entry["id"]


def test_undo_refuses_twice_and_unknown_ids(log: ActionLog, tmp_path: Path) -> None:
    entry = log._write_text(tmp_path / "b.txt", "two\n")
    log.undo(entry["id"])
    with pytest.raises(UndoRefused):
        log.undo(entry["id"])
    with pytest.raises(ActionLogError):
        log.undo("act-doesnotexist")


def test_every_row_carries_the_exact_target(log: ActionLog, tmp_path: Path) -> None:
    target = tmp_path / "Documents" / "notes.txt"
    target.parent.mkdir()
    log._write_text(target, "x\n")
    log._read_text(target)
    for entry in log.entries():
        assert entry["target"] == str(target.resolve())
