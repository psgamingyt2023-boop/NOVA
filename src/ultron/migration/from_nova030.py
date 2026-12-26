# NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
"""Carry the old NOVA's memories into this NOVA, once, on first run.

The NOVA before this fork (v0.30 and earlier) kept its memories in a SQLite
table at ``%LOCALAPPDATA%\\NOVA\\NOVA\\memory.sqlite3``: one row per fact with
``content``, ``category`` and ``created_at``. This fork keeps its facts in a
JSONL file under its own config directory. Nothing re-creates the old rows, so
they are imported here before the app starts talking to him.

Rules this module keeps:

* the old data is opened read-only and never modified or deleted;
* the import runs once, marked by a file in this fork's config directory, so a
  later start does not duplicate anything;
* a fact already present (same text) is skipped;
* any failure is reported to the caller, never raised into a start.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

from ultron.core.paths import get_config_dir

MARKER_NAME = "nova030-import.json"
LEGACY_SOURCE = "NOVA 0.30 memory import"


@dataclass
class ImportReport:
    legacy_dir: str = ""
    found: int = 0
    imported: int = 0
    skipped: int = 0
    already_done: bool = False
    error: str = ""
    notes: list[str] = field(default_factory=list)


def _localappdata() -> Path | None:
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) if base else None


def legacy_data_dirs() -> list[Path]:
    """Every place the old NOVA may have kept its data, newest guess first."""
    out: list[Path] = []
    base = _localappdata()
    if base:
        # QStandardPaths puts organisation/application, and the old credentials
        # helper wrote straight into %LOCALAPPDATA%\NOVA - both are checked.
        out.append(base / "NOVA" / "NOVA")
        out.append(base / "NOVA")
    out.append(Path.home() / ".nova")
    return out


def legacy_memory_db() -> Path | None:
    for d in legacy_data_dirs():
        candidate = d / "memory.sqlite3"
        if candidate.is_file():
            return candidate
    return None


def _read_legacy_rows(db: Path) -> list[tuple[str, str, str]]:
    uri = f"file:{db.as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5)
    except sqlite3.Error:
        # mode=ro needs the file to exist and be readable; a copied db on a
        # locked profile is still readable this way, so nothing else to try.
        raise
    try:
        cur = conn.execute("SELECT content, category, created_at FROM memories")
        return [(str(c or ""), str(cat or "general"), str(at or "")) for c, cat, at in cur]
    finally:
        conn.close()


def _parse_created_at(raw: str) -> float:
    raw = (raw or "").strip()
    if not raw:
        return time.time()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return time.mktime(time.strptime(raw, fmt))
        except ValueError:
            continue
    try:
        return float(raw)
    except ValueError:
        return time.time()


def _existing_texts(path: Path) -> set[str]:
    texts: set[str] = set()
    if not path.exists():
        return texts
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return texts
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except (json.JSONDecodeError, ValueError):
            continue
        text = str(obj.get("text", "")).strip()
        if text:
            texts.add(text)
    return texts


def run(config_dir: Path | None = None, dry_run: bool = False) -> ImportReport:
    """Import the old NOVA's memories into this NOVA's fact store, once."""
    report = ImportReport()
    base = Path(config_dir) if config_dir else get_config_dir()
    marker = base / MARKER_NAME
    facts_path = base / "memory_facts.jsonl"

    if marker.exists():
        report.already_done = True
        return report

    db = legacy_memory_db()
    if db is None:
        report.notes.append("no old NOVA memory database found; nothing to import")
        if not dry_run:
            _write_marker(marker, report)
        return report
    report.legacy_dir = str(db.parent)

    try:
        rows = _read_legacy_rows(db)
    except sqlite3.Error as e:
        report.error = f"could not read {db}: {e}"
        return report

    report.found = len(rows)
    seen = _existing_texts(facts_path)
    fresh: list[dict] = []
    for content, category, created_at in rows:
        text = content.strip()
        if not text:
            report.skipped += 1
            continue
        if text in seen:
            report.skipped += 1
            continue
        seen.add(text)
        fresh.append(
            {
                "text": text,
                "source": f"{LEGACY_SOURCE} ({category})",
                "created_at": _parse_created_at(created_at),
                "trust": "auto",
            }
        )

    report.imported = len(fresh)
    if dry_run or not fresh:
        if not dry_run:
            _write_marker(marker, report)
        return report

    facts_path.parent.mkdir(parents=True, exist_ok=True)
    with facts_path.open("a", encoding="utf-8") as f:
        for fact in fresh:
            f.write(json.dumps(fact, ensure_ascii=False) + "\n")
    _write_marker(marker, report)
    return report


def _write_marker(marker: Path, report: ImportReport) -> None:
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(
        json.dumps(
            {
                "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "legacy_dir": report.legacy_dir,
                "found": report.found,
                "imported": report.imported,
                "skipped": report.skipped,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
