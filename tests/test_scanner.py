import tempfile
from pathlib import Path
from app.file_intelligence.scanner import iter_files, filter_by_extension

def test_scans_and_filters():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root/"a.pdf").write_text("x")
        (root/"b.txt").write_text("y")
        found = list(iter_files(root))
        assert len(found) == 2
        assert [x.name for x in filter_by_extension(found, {"pdf"})] == ["a.pdf"]
