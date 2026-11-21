import tempfile
from pathlib import Path

from app.file_intelligence.indexer import index_folder, search_index


def test_index_and_search_text_locally():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "documents"
        root.mkdir()
        (root / "climate-notes.txt").write_text(
            "Atmosphere and climate affect the water cycle.", encoding="utf-8"
        )
        database = Path(tmp) / "nova.sqlite3"

        first = index_folder(root, database)
        assert first["indexed"] == 1
        results = search_index(database, "climate water")
        assert len(results) == 1
        assert results[0]["name"] == "climate-notes.txt"

        second = index_folder(root, database)
        assert second["indexed"] == 0
        assert second["skipped"] == 1
