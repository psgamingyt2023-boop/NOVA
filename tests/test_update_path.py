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
