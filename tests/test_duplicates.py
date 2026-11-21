import tempfile
from pathlib import Path

from app.file_intelligence.duplicates import find_duplicates
from app.file_intelligence.scanner import iter_files


def test_finds_same_content_and_ignores_same_size_different_content():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "one.txt").write_text("same", encoding="utf-8")
        (root / "two.txt").write_text("same", encoding="utf-8")
        (root / "three.txt").write_text("else", encoding="utf-8")

        matches = find_duplicates(iter_files(root))
        assert len(matches) == 1
        paths = next(iter(matches.values()))
        assert set(Path(path).name for path in paths) == {"one.txt", "two.txt"}
        assert (root / "one.txt").read_text(encoding="utf-8") == "same"
