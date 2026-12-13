"""Upgrading must not cost him anything he had.

The installer cannot run on this machine, so this tests the parts an upgrade
actually depends on: the data files the old version wrote, the settings store,
and the installer script's own promises about where it installs and what it
deletes.
"""
import sqlite3
from pathlib import Path

from app.core.memory_store import MemoryStore
from app.core.personal_memory import PersonalMemory

ROOT = Path(__file__).resolve().parents[1]
ISS = ROOT / "installer" / "NOVA.iss"


def _old_version_memory(path):
    """A database exactly as an older build left it: one table, a few rows."""
    connection = sqlite3.connect(path)
    connection.execute("""
        CREATE TABLE memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL COLLATE NOCASE UNIQUE,
            category TEXT NOT NULL DEFAULT 'general',
            created_at TEXT NOT NULL
        )
    """)
    connection.execute(
        "INSERT INTO memories(content, category, created_at) VALUES (?, ?, ?)",
        ("Likes filter coffee", "preference", "2026-12-01T10:00:00+00:00"),
    )
    connection.commit()
    connection.close()


def test_memory_from_an_older_build_survives_the_upgrade(tmp_path):
    path = tmp_path / "memory.sqlite3"
    _old_version_memory(path)
    store = MemoryStore(path)
    assert store.recovered_from is None
    contents = [row["content"] for row in store.list_all()]
    assert "Likes filter coffee" in contents


def test_personal_records_survive_a_reopen(tmp_path):
    path = tmp_path / "personal.sqlite3"
    first = PersonalMemory(path)
    first.remember("person", "my sister Riya is visiting", subject="Riya")
    first.remember("preference", "likes filter coffee")

    second = PersonalMemory(path)
    contents = [row["content"] for row in second.all()]
    assert "likes filter coffee" in " ".join(contents).lower()
    assert len(contents) >= 2


def test_a_newer_build_adds_its_tables_without_touching_old_rows(tmp_path):
    path = tmp_path / "personal.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("""
        CREATE TABLE records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            subject TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL,
            context TEXT NOT NULL DEFAULT '',
            sensitivity TEXT NOT NULL DEFAULT 'normal',
            source TEXT NOT NULL DEFAULT 'said',
            source_ref TEXT NOT NULL DEFAULT '',
            stated_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    connection.execute(
        "INSERT INTO records(kind, content, stated_at, updated_at) VALUES (?, ?, ?, ?)",
        ("preference", "likes chai", "2026-12-01T10:00:00+00:00", "2026-12-01T10:00:00+00:00"),
    )
    connection.commit()
    connection.close()

    store = PersonalMemory(path)
    assert any(row["content"] == "likes chai" for row in store.all())
    # The newer table exists now, which is what an upgrade adds.
    assert store.care_seen() == set()


def test_settings_survive_a_restart(tmp_path):
    from PySide6.QtCore import QSettings

    path = tmp_path / "settings.ini"
    first = QSettings(str(path), QSettings.Format.IniFormat)
    first.setValue("voice/wake_phrase", "hey nova")
    first.setValue("memory/personal_enabled", True)
    first.sync()
    del first

    second = QSettings(str(path), QSettings.Format.IniFormat)
    assert second.value("voice/wake_phrase", "", str) == "hey nova"
    assert second.value("memory/personal_enabled", False, bool) is True


def test_the_installer_upgrades_in_place_and_keeps_data():
    text = ISS.read_text()
    # The same AppId is what makes Inno treat a new build as an upgrade rather
    # than a second product.
    assert "AppId={{8F2B17E4-29AC-4A54-91A2-5A2C9E13F04D}" in text
    assert "UsePreviousAppDir=yes" in text
    # The program goes under Programs; the data lives in the app-data folder,
    # which the installer never writes to and never deletes.
    assert "DefaultDirName={localappdata}\\Programs\\NOVA" in text
    assert "[UninstallDelete]" not in text
    assert "personal.sqlite3" not in text


def test_the_installer_carries_the_current_version():
    """The installer and the app must agree on which build this is."""
    from app.core.version import APP_VERSION

    text = ISS.read_text()
    assert '#define AppVersion "%s"' % APP_VERSION in text
