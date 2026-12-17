"""The update path he actually uses: GitHub releases, no key, and what changed."""
import io
import json

import pytest

from app.core import updater


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def read(self, size=-1):
        return json.dumps(self.payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _release_payload(body="Windows installer for NOVA, built by GitHub Actions.\n\n"
                          "**What changed in this build (0.17.0)**\n\n"
                          "- **Something real.** It does a thing now.\n"):
    return {
        "tag_name": "v0.17.0",
        "name": "NOVA v0.17.0",
        "published_at": "2026-12-17T05:00:00Z",
        "body": body,
        "assets": [{"name": "NOVA-Setup-x64.exe",
                    "browser_download_url": "https://example.test/NOVA-Setup-x64.exe",
                    "size": 326810895}],
    }


def test_the_latest_release_is_read_without_a_key(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout=0):
        seen["url"] = request.full_url
        seen["headers"] = dict(request.headers)
        return FakeResponse(_release_payload())

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    release = updater.latest_release()
    assert release.tag == "v0.17.0"
    assert release.version == "0.17.0"
    assert release.size == 326810895
    # Nothing secret goes out: a user agent and a JSON accept header, nothing else.
    assert not any("auth" in key.casefold() for key in seen["headers"])
    assert "Authorization" not in seen["headers"]


def test_the_release_notes_drop_the_boilerplate():
    notes = updater.release_notes(_release_payload()["body"])
    assert "Windows installer for NOVA" not in notes
    assert "Something real" in notes


def test_the_notes_are_trimmed_rather_than_dumped():
    body = "\n".join("- line %d" % number for number in range(400))
    notes = updater.release_notes(body, limit=200)
    assert len(notes) < 260
    assert notes.endswith("...")


def test_the_prompt_shows_what_changed_and_the_size():
    release = updater.Release(tag="v0.17.0", name="NOVA v0.17.0",
                              url="https://example.test/x.exe", size=10 * 1024 * 1024,
                              notes="- **Something real.** It does a thing now.")
    text = updater.update_prompt(release, "0.16.0")
    assert "v0.17.0" in text
    assert "You have 0.16.0" in text
    assert "10.0 MB" in text
    assert "What changed:" in text
    assert "Something real" in text
    assert "Download it and install now?" in text


def test_a_newer_tag_is_newer_and_the_same_one_is_not():
    assert updater.is_newer("v0.17.0", "0.16.0") is True
    assert updater.is_newer("v0.16.0", "0.16.0") is False
    assert updater.is_newer("v0.16.9", "0.16.10") is False


def test_a_failed_check_says_so_and_changes_nothing(monkeypatch):
    def boom(request, timeout=0):
        raise OSError("no network")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    with pytest.raises(updater.UpdateError) as error:
        updater.latest_release()
    assert "could not reach GitHub" in str(error.value)


def test_the_install_command_keeps_his_data_and_restarts(monkeypatch, tmp_path):
    installer = tmp_path / "NOVA-Setup-x64.exe"
    installer.write_bytes(b"x")
    command = updater.install_command(installer)
    assert "/SILENT" in command
    assert "/CLOSEAPPLICATIONS" in command
    assert "/NORESTART" in command


def test_update_yourself_goes_to_github_not_firebase(monkeypatch):
    """The phrase he uses must read the published release, with no Firebase involved."""
    from tests.test_ui_render import _open_window

    app, window = _open_window()
    try:
        calls = []
        monkeypatch.setattr(window, "check_for_updates",
                            lambda: calls.append("github"))
        monkeypatch.setattr(window, "update_from_firebase",
                            lambda: calls.append("firebase"))
        window.chat_input.setText("update yourself")
        window.send_chat()
        assert calls == ["github"]
    finally:
        window.close()
        app.processEvents()


def test_naming_firebase_still_reaches_the_parked_path(monkeypatch):
    from tests.test_ui_render import _open_window

    app, window = _open_window()
    try:
        calls = []
        monkeypatch.setattr(window, "check_for_updates",
                            lambda: calls.append("github"))
        monkeypatch.setattr(window, "update_from_firebase",
                            lambda: calls.append("firebase"))
        window.chat_input.setText("update from firebase")
        window.send_chat()
        assert calls == ["firebase"]
    finally:
        window.close()
        app.processEvents()


# -- the digest guard ------------------------------------------------------

import hashlib


def _written(tmp_path, payload=b"installer bytes"):
    path = tmp_path / "NOVA-Setup-x64.exe"
    path.write_bytes(payload)
    return path, hashlib.sha256(payload).hexdigest()


def test_a_matching_pinned_digest_is_accepted(tmp_path, monkeypatch):
    from app.core import pinned_digests

    path, digest = _written(tmp_path)
    monkeypatch.setitem(pinned_digests.PINNED_SHA256, "0.18.0", digest)
    release = updater.Release(tag="v0.18.0", name="NOVA", url="https://x/y.exe", size=1)
    assert updater.verify_download(path, release) == digest


def test_the_release_digest_is_used_when_we_pinned_none(tmp_path):
    path, digest = _written(tmp_path)
    release = updater.Release(tag="v0.99.0", name="NOVA", url="https://x/y.exe", size=1,
                              digest="sha256:" + digest)
    assert updater.verify_download(path, release) == digest


def test_a_pinned_digest_beats_the_release_digest(tmp_path, monkeypatch):
    from app.core import pinned_digests

    path, digest = _written(tmp_path)
    monkeypatch.setitem(pinned_digests.PINNED_SHA256, "0.18.0", "0" * 64)
    release = updater.Release(tag="v0.18.0", name="NOVA", url="https://x/y.exe", size=1,
                              digest="sha256:" + digest)
    with pytest.raises(updater.UpdateError):
        updater.verify_download(path, release)


def test_a_wrong_digest_deletes_the_file_and_refuses(tmp_path):
    path, _digest = _written(tmp_path)
    release = updater.Release(tag="v0.99.0", name="NOVA", url="https://x/y.exe", size=1,
                              digest="sha256:" + "1" * 64)
    with pytest.raises(updater.UpdateError) as error:
        updater.verify_download(path, release)
    assert "does not match the digest" in str(error.value)
    assert not path.exists()


def test_a_build_with_no_digest_fails_closed(tmp_path):
    path, _digest = _written(tmp_path)
    release = updater.Release(tag="v0.99.0", name="NOVA", url="https://x/y.exe", size=1)
    with pytest.raises(updater.UpdateError) as error:
        updater.verify_download(path, release)
    assert "publishes no digest" in str(error.value)
    assert not path.exists()


def test_size_alone_is_not_enough_to_run_anything(tmp_path, monkeypatch):
    """The old path trusted the byte count; now an unverified file never runs."""
    monkeypatch.setattr(updater.sys, "platform", "win32")
    path, _digest = _written(tmp_path)
    with pytest.raises(updater.UpdateError) as error:
        updater.apply_update(path)
    assert "not verified" in str(error.value)
    with pytest.raises(updater.UpdateError):
        updater.apply_update(path, verified_digest="")


def test_a_verified_installer_is_run(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(updater.sys, "platform", "win32")
    monkeypatch.setattr(updater.subprocess, "Popen",
                        lambda command, **kwargs: started.append(command))
    path, digest = _written(tmp_path)
    assert updater.apply_update(path, verified_digest=digest) is True
    assert started and started[0][0] == str(path)


def test_the_download_refuses_to_hand_back_an_unchecked_file(tmp_path, monkeypatch):
    payload = b"real bytes"

    class Response:
        headers = {"Content-Length": str(len(payload))}

        def read(self, size=-1):
            if getattr(self, "_done", False):
                return b""
            self._done = True
            return payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout=0: Response())
    release = updater.Release(tag="v0.99.0", name="NOVA",
                              url="https://x/y.exe", size=len(payload),
                              digest="sha256:" + "2" * 64)
    with pytest.raises(updater.UpdateError):
        updater.download_installer(release, tmp_path / "out.exe")
    assert not (tmp_path / "out.exe").exists()
