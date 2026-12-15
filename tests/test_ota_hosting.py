"""Hosting as an update source: public files, no key, and a manifest we can build."""
import hashlib
import json
from pathlib import Path
from unittest import mock

from app.core import ota

HOSTING_URL = "https://nova-a9206.web.app/ota/manifest.json"
STORAGE_URL = "https://storage.googleapis.com/nova-a9206.appspot.com/ota/manifest.json"


def test_hosting_is_public_and_storage_is_not():
    assert ota.source_kind(HOSTING_URL) == "hosting"
    assert ota.needs_credential(HOSTING_URL) is False
    assert ota.source_kind(STORAGE_URL) == "storage"
    assert ota.needs_credential(STORAGE_URL) is True
    assert ota.source_kind("https://example.com/ota/manifest.json") == "other"
    assert ota.needs_credential("https://example.com/ota/manifest.json") is False


def test_site_becomes_a_manifest_url():
    assert ota.manifest_url_from_site("nova-a9206.web.app") == HOSTING_URL
    assert ota.manifest_url_from_site("https://nova-a9206.web.app") == HOSTING_URL
    assert ota.manifest_url_from_site(HOSTING_URL) == HOSTING_URL
    assert ota.manifest_url_from_site("") == ""


def _release(root: Path) -> Path:
    (root / "app" / "core").mkdir(parents=True)
    (root / "app" / "core" / "ota.py").write_text("print('ota')\n", encoding="utf-8")
    (root / "app" / "__init__.py").write_text("", encoding="utf-8")
    (root / "main.py").write_text("print('main')\n", encoding="utf-8")
    (root / "app" / "core" / "__pycache__").mkdir()
    (root / "app" / "core" / "__pycache__" / "ota.cpython-312.pyc").write_bytes(b"x")
    (root / "tests").mkdir()
    (root / "tests" / "test_thing.py").write_text("pass\n", encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "guide.md").write_text("# guide\n", encoding="utf-8")
    (root / "README.md").write_text("# nova\n", encoding="utf-8")
    return root


def test_manifest_lists_program_files_only(tmp_path):
    release = _release(tmp_path / "code")
    manifest = ota.build_manifest(release, "0.14.0",
                                  "https://nova-a9206.web.app/ota/files/", "notes")
    paths = [item["path"] for item in manifest["files"]]
    assert paths == ["app/__init__.py", "app/core/ota.py", "main.py"]
    assert manifest["version"] == "0.14.0"
    assert manifest["base_url"] == "https://nova-a9206.web.app/ota/files/"
    entry = next(item for item in manifest["files"] if item["path"] == "main.py")
    # Read the bytes that are really on disk: Windows writes \r\n for a text file,
    # and the hash must be of the file, not of what the test expected to write.
    on_disk = (release / "main.py").read_bytes()
    assert entry["size"] == len(on_disk)
    assert entry["sha256"] == hashlib.sha256(on_disk).hexdigest()


def test_generated_manifest_parses_and_urls_point_at_the_site(tmp_path):
    release = _release(tmp_path / "code")
    manifest = ota.build_manifest(release, "0.14.0",
                                  "https://nova-a9206.web.app/ota/files/")
    parsed = ota.parse_manifest(json.dumps(manifest))
    assert parsed.version == "0.14.0"
    entry = next(item for item in parsed.files if item.path == "app/core/ota.py")
    assert ota.entry_url(parsed, entry) == \
        "https://nova-a9206.web.app/ota/files/app/core/ota.py"


def test_publish_tree_puts_the_manifest_beside_the_files(tmp_path):
    release = _release(tmp_path / "code")
    manifest = ota.build_manifest(release, "0.14.0",
                                  "https://nova-a9206.web.app/ota/files/")
    tree = ota.publish_tree(release, manifest)
    assert tree["ota/manifest.json"] is None
    assert tree["ota/files/main.py"] == release / "main.py"
    assert all(key.startswith("ota/") for key in tree)


def test_worker_does_not_touch_the_credential_for_hosting(tmp_path):
    from app.ui.ota_worker import OtaWorker

    manifest = {"version": "0.14.0", "base_url": "https://nova-a9206.web.app/ota/files/",
                "files": [{"path": "main.py", "sha256": "0" * 64, "size": 4}]}
    worker = OtaWorker(HOSTING_URL, tmp_path / "code")
    calls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size=-1):
            return json.dumps(manifest).encode()

    def fake_urlopen(request, timeout=0):
        calls.append(request)
        return Response()

    with mock.patch("app.core.credentials.get_secret") as get_secret, \
            mock.patch("urllib.request.urlopen", fake_urlopen), \
            mock.patch.object(ota, "apply_release", return_value=ota.Plan()):
        failures = []
        worker.failed.connect(failures.append)
        worker.run()

    assert get_secret.call_count == 0
    assert failures == []
    assert "Authorization" not in calls[0].headers


def test_worker_still_asks_for_a_key_in_storage(tmp_path):
    from app.ui.ota_worker import OtaWorker

    worker = OtaWorker(STORAGE_URL, tmp_path / "code")
    failures = []
    worker.failed.connect(failures.append)
    with mock.patch("app.core.credentials.get_secret", return_value=""):
        worker.run()
    assert failures and "service account" in failures[0]
