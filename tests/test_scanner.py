import tempfile
from pathlib import Path
from threading import Event

import pytest

from app.file_intelligence.scanner import iter_files, filter_by_extension


def test_scans_and_filters():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.pdf").write_text("x")
        (root / "b.txt").write_text("y")
        found = list(iter_files(root))
        assert len(found) == 2
        assert [item.name for item in filter_by_extension(found, {"pdf"})] == ["a.pdf"]


def test_hidden_files_are_skipped_by_default():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / ".secret.txt").write_text("hidden")
        (root / "visible.txt").write_text("visible")
        assert [item.name for item in iter_files(root)] == ["visible.txt"]
        assert len(list(iter_files(root, include_hidden=True))) == 2


def test_missing_root_raises():
    with tempfile.TemporaryDirectory() as tmp:
        with pytest.raises(NotADirectoryError):
            list(iter_files(Path(tmp) / "missing"))


def test_stop_event_stops_scan():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.txt").write_text("a")
        stop = Event()
        stop.set()
        assert list(iter_files(root, stop_event=stop)) == []
