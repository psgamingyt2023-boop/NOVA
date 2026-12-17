"""One-click update: version compare, size check, and an honest failure."""
import json
from pathlib import Path

import hashlib

import pytest

from app.core import updater


def test_version_compare():
    assert updater.is_newer("v0.13.0", "0.12.0")
    assert updater.is_newer("0.12.1", "0.12.0")
    assert not updater.is_newer("v0.12.0", "0.12.0")
    assert not updater.is_newer("v0.9.0", "0.12.0")


class _Response:
    def __init__(self, body=b"", headers=None):
        self._body = body
        self.headers = headers or {}
        self._done = False

    def read(self, size=-1):
        if self._done:
            return b""
        self._done = True
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_the_latest_release_is_read_from_the_published_assets(monkeypatch):
    payload = {"tag_name": "v0.13.0", "name": "NOVA v0.13.0",
               "assets": [{"name": "NOVA-Setup-x64.exe",
                           "browser_download_url": "https://example.test/NOVA.exe",
                           "size": 1234}]}
    monkeypatch.setattr(updater.urllib.request, "urlopen",
                        lambda request, timeout=0: _Response(json.dumps(payload).encode()))
    release = updater.latest_release()
    assert release.tag == "v0.13.0"
    assert release.size == 1234
    assert release.version == "0.13.0"


def test_a_release_without_the_installer_says_so(monkeypatch):
    payload = {"tag_name": "v0.13.0", "assets": []}
    monkeypatch.setattr(updater.urllib.request, "urlopen",
                        lambda request, timeout=0: _Response(json.dumps(payload).encode()))
    with pytest.raises(updater.UpdateError) as error:
        updater.latest_release()
    assert "no NOVA-Setup-x64.exe" in str(error.value)


def test_a_download_of_the_wrong_size_is_thrown_away(tmp_path, monkeypatch):
    release = updater.Release(tag="v0.13.0", name="x", url="https://example.test/a.exe",
                              size=999)
    monkeypatch.setattr(updater.urllib.request, "urlopen",
                        lambda request, timeout=0: _Response(b"short",
                                                             {"Content-Length": "5"}))
    with pytest.raises(updater.UpdateError) as error:
        updater.download_installer(release, tmp_path / "NOVA.exe")
    assert "wrong size" in str(error.value)
    assert not (tmp_path / "NOVA.exe").exists()
    assert not (tmp_path / "NOVA.part").exists()


def test_a_good_download_is_kept(tmp_path, monkeypatch):
    payload = b"installer bytes"
    release = updater.Release(tag="v0.13.0", name="x", url="https://example.test/a.exe",
                              size=len(payload),
                              digest="sha256:" + hashlib.sha256(payload).hexdigest())
    monkeypatch.setattr(updater.urllib.request, "urlopen",
                        lambda request, timeout=0: _Response(
                            payload, {"Content-Length": str(len(payload))}))
    path = updater.download_installer(release, tmp_path / "NOVA.exe")
    assert path.read_bytes() == payload


def test_the_install_command_keeps_his_data_and_asks_nothing(tmp_path):
    command = updater.install_command(tmp_path / "NOVA.exe")
    assert "/SILENT" in command
    assert "/CLOSEAPPLICATIONS" in command
    assert "/NORESTART" in command


def test_a_missing_installer_is_refused_before_anything_runs(tmp_path):
    with pytest.raises(updater.UpdateError):
        updater.apply_update(tmp_path / "not-here.exe")


def test_the_note_names_what_survives():
    note = updater.data_survives_note()
    assert "Memories" in note and "models" in note and "settings" in note
