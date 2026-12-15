"""Over-the-air updates: only what changed, no stacking, and a real rollback."""
import hashlib
import json
from pathlib import Path

import pytest

from app.core import ota


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_for(files: dict, version="1.2.0", base="https://example.test/releases/1.2.0/"):
    return ota.Manifest(
        version=version, base_url=base,
        files=[ota.FileEntry(path=path, sha256=digest(data), size=len(data))
               for path, data in files.items()])


def fake_fetch(store):
    """Serve the release from a dict instead of the network."""
    calls = []

    def fetch(url, destination, token):
        calls.append(url)
        name = url.rsplit("/", 1)[-1]
        if name not in store:
            raise FileNotFoundError(name)
        Path(destination).write_bytes(store[name])

    fetch.calls = calls
    return fetch


def test_the_manifest_is_validated_before_anything_is_downloaded():
    with pytest.raises(ota.OTAError):
        ota.parse_manifest({"version": "", "files": []})
    with pytest.raises(ota.OTAError):
        ota.parse_manifest({"version": "1", "files": [{"path": "../evil.py",
                                                       "sha256": "0" * 64}]})
    with pytest.raises(ota.OTAError):
        ota.parse_manifest({"version": "1", "files": [{"path": "a.py", "sha256": "nope"}]})
    good = ota.parse_manifest({"version": "1.2.0",
                               "files": [{"path": "a.py", "sha256": "a" * 64}]})
    assert good.version == "1.2.0"


def test_only_changed_files_are_downloaded(tmp_path):
    code = tmp_path / "code"
    code.mkdir()
    (code / "same.py").write_bytes(b"unchanged")
    (code / "old.py").write_bytes(b"old version")
    release = {"same.py": b"unchanged", "old.py": b"new version", "fresh.py": b"brand new"}
    manifest = manifest_for(release)
    fetch = fake_fetch(release)
    plan = ota.apply_release(manifest, code, fetch=fetch)
    assert [entry.path for entry in plan.download] == ["old.py", "fresh.py"]
    assert [entry.path for entry in plan.keep] == ["same.py"]
    assert sorted(fetch.calls) == sorted([
        "https://example.test/releases/1.2.0/old.py",
        "https://example.test/releases/1.2.0/fresh.py"])
    assert (code / "fresh.py").read_bytes() == b"brand new"
    assert (code / "old.py").read_bytes() == b"new version"


def test_the_old_release_does_not_pile_up(tmp_path):
    code = tmp_path / "code"
    code.mkdir()
    (code / "gone.py").write_bytes(b"delete me")
    (code / "keep.py").write_bytes(b"keep")
    release = {"keep.py": b"keep"}
    ota.apply_release(manifest_for(release), code, fetch=fake_fetch(release))
    assert not (code / "gone.py").exists(), "a file the new release does not list survived"
    previous = tmp_path / "code.previous"
    assert previous.is_dir(), "the previous release must be kept for a rollback"
    assert (previous / "gone.py").exists()


def test_a_hash_mismatch_stops_the_update_and_changes_nothing(tmp_path):
    code = tmp_path / "code"
    code.mkdir()
    (code / "app.py").write_bytes(b"current")
    manifest = manifest_for({"app.py": b"expected bytes"})
    broken = fake_fetch({"app.py": b"tampered bytes"})
    with pytest.raises(ota.OTAError) as error:
        ota.apply_release(manifest, code, fetch=broken)
    assert "did not match its hash" in str(error.value)
    assert (code / "app.py").read_bytes() == b"current"
    assert not (tmp_path / "code.staging").exists()


def test_a_failed_start_can_be_rolled_back(tmp_path):
    code = tmp_path / "code"
    code.mkdir()
    (code / "app.py").write_bytes(b"v1")
    release = {"app.py": b"v2"}
    ota.apply_release(manifest_for(release, version="2.0.0"), code, fetch=fake_fetch(release))
    assert (code / "app.py").read_bytes() == b"v2"
    assert ota.installed_version(code) == "2.0.0"
    assert ota.rollback(code) is True
    assert (code / "app.py").read_bytes() == b"v1"
    assert ota.rollback(code) is False, "nothing left to roll back to"


def test_progress_is_reported_per_file(tmp_path):
    code = tmp_path / "code"
    code.mkdir()
    release = {"a.py": b"one", "b.py": b"two"}
    seen = []
    ota.apply_release(manifest_for(release), code, fetch=fake_fetch(release),
                      progress=lambda path, done, total: seen.append((path, done, total)))
    assert seen[-1][1] == seen[-1][2] == 2
    assert [row[0] for row in seen] == ["a.py", "b.py"]


def test_a_manifest_without_a_base_url_says_so(tmp_path):
    code = tmp_path / "code"
    code.mkdir()
    manifest = manifest_for({"a.py": b"x"}, base="")
    with pytest.raises(ota.OTAError) as error:
        ota.apply_release(manifest, code, fetch=fake_fetch({"a.py": b"x"}))
    assert "base_url" in str(error.value)


def test_a_service_account_file_without_a_key_is_refused():
    with pytest.raises(ota.OTAError) as error:
        ota.service_account_token({"client_email": "x@y.iam.gserviceaccount.com",
                                   "private_key": "not a key"})
    assert "missing its email or its key" in str(error.value)
