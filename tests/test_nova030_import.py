# NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
"""The one-time import from the NOVA that came before this fork."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from ultron.migration import from_nova030


def _make_legacy_db(root: Path, rows: list[tuple[str, str, str]]) -> Path:
    data = root / "NOVA" / "NOVA"
    data.mkdir(parents=True)
    db = data / "memory.sqlite3"
    conn = sqlite3.connect(db)
    conn.execute(
        """
        CREATE TABLE memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL COLLATE NOCASE UNIQUE,
            category TEXT NOT NULL DEFAULT 'general',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.executemany(
        "INSERT INTO memories (content, category, created_at) VALUES (?,?,?)", rows
    )
    conn.commit()
    conn.close()
    return db


def test_imports_every_row_and_leaves_the_old_file_alone(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    legacy = _make_legacy_db(
        tmp_path / "LocalAppData",
        [
            ("Poorav studies at DTU", "identity", "2026-12-01T09:30:00"),
            ("Prefers Hinglish", "preference", "2026-12-02 10:00:00"),
        ],
    )
    before = legacy.read_bytes()
    config = tmp_path / "config"

    report = from_nova030.run(config_dir=config)

    assert report.imported == 2, report
    assert legacy.read_bytes() == before, "the old database must not be touched"
    facts = [
        json.loads(line)
        for line in (config / "memory_facts.jsonl").read_text().splitlines()
        if line.strip()
    ]
    assert [f["text"] for f in facts] == ["Poorav studies at DTU", "Prefers Hinglish"]
    assert all(f["source"].startswith("NOVA 0.30 memory import") for f in facts)
    assert all(f["trust"] == "auto" for f in facts)
    assert facts[0]["created_at"] > 0


def test_runs_once_so_a_restart_does_not_duplicate(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    _make_legacy_db(tmp_path / "LocalAppData", [("one fact", "general", "2026-12-01")])
    config = tmp_path / "config"

    assert from_nova030.run(config_dir=config).imported == 1
    second = from_nova030.run(config_dir=config)

    assert second.already_done is True
    assert second.imported == 0
    lines = [
        line
        for line in (config / "memory_facts.jsonl").read_text().splitlines()
        if line.strip()
    ]
    assert len(lines) == 1


def test_keeps_facts_already_present_and_skips_duplicates(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    _make_legacy_db(
        tmp_path / "LocalAppData",
        [("shared fact", "general", "2026-12-01"), ("new fact", "general", "2026-12-01")],
    )
    config = tmp_path / "config"
    config.mkdir()
    (config / "memory_facts.jsonl").write_text(
        json.dumps(
            {
                "text": "shared fact",
                "source": "typed by him",
                "created_at": 1.0,
                "trust": "trusted",
            }
        )
        + "\n"
    )

    report = from_nova030.run(config_dir=config)

    assert report.found == 2
    assert report.imported == 1
    assert report.skipped == 1


def test_no_old_database_is_not_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    monkeypatch.setattr(from_nova030, "legacy_data_dirs", lambda: [tmp_path / "nothing"])

    report = from_nova030.run(config_dir=tmp_path / "config")

    assert report.imported == 0
    assert report.error == ""
    assert report.notes


def test_dry_run_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    _make_legacy_db(tmp_path / "LocalAppData", [("a fact", "general", "2026-12-01")])
    config = tmp_path / "config"

    report = from_nova030.run(config_dir=config, dry_run=True)

    assert report.imported == 1
    assert not (config / "memory_facts.jsonl").exists()
    assert not (config / from_nova030.MARKER_NAME).exists()
