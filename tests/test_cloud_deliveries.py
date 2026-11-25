import io
import zipfile

import pytest

from app.intelligence.cloud_deliveries import CloudDeliveryError, _safe_extract


def _archive(entries):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries:
            archive.writestr(name, content)
    return output.getvalue()


def _delivery():
    return {
        "task_id": "12345678-1234-4234-8234-123456789abc",
        "project_id": "abcdefab-cdef-4abc-8def-abcdefabcdef",
        "project_name": "demo-project",
    }


def test_safe_extract_creates_project_and_is_idempotent(tmp_path):
    archive = _archive([("README.md", "# Demo"), ("src/main.py", "print('hi')")])
    folder = _safe_extract(archive, tmp_path, _delivery())
    assert (folder / "README.md").read_text() == "# Demo"
    assert (folder / "src" / "main.py").read_text() == "print('hi')"
    assert _safe_extract(archive, tmp_path, _delivery()) == folder


def test_safe_extract_rejects_path_traversal(tmp_path):
    archive = _archive([("../outside.txt", "unsafe")])
    with pytest.raises(CloudDeliveryError, match="unsafe file path"):
        _safe_extract(archive, tmp_path, _delivery())
    assert not (tmp_path.parent / "outside.txt").exists()


def test_safe_extract_rejects_absolute_and_windows_paths(tmp_path):
    for name in ("/outside.txt", r"..\\outside.txt", "C:/outside.txt"):
        archive = _archive([(name, "unsafe")])
        with pytest.raises(CloudDeliveryError):
            _safe_extract(archive, tmp_path, _delivery())


def test_safe_extract_does_not_overwrite_unrelated_folder(tmp_path):
    target = tmp_path / "demo-project_12345678"
    target.mkdir()
    (target / "important.txt").write_text("keep")
    archive = _archive([("README.md", "# Demo")])
    with pytest.raises(CloudDeliveryError, match="refusing to overwrite"):
        _safe_extract(archive, tmp_path, _delivery())
    assert (target / "important.txt").read_text() == "keep"


def test_safe_extract_rejects_invalid_archive(tmp_path):
    with pytest.raises(CloudDeliveryError):
        _safe_extract(b"not a zip", tmp_path, _delivery())
