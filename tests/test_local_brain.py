"""NOVA's own brain: installed, verified, started, and honest about itself."""
import json
from pathlib import Path

import pytest

from app.intelligence import local_brain


def _small_model(size=16):
    """A model record with a tiny byte count, so a test never writes a gigabyte."""
    real = local_brain.MODELS["fast"]
    return local_brain.Model(
        key=real.key, label=real.label,
        parts=(local_brain.Part(filename=real.filename, url=real.url,
                                sha256=real.sha256, bytes=size),),
        note=real.note, ability=real.ability, working_set_gb=real.working_set_gb)


def test_nothing_is_installed_in_a_fresh_folder(tmp_path):
    assert local_brain.installed_model(tmp_path) is None
    assert not local_brain.server_installed(tmp_path)
    line = local_brain.status_line(tmp_path)
    assert "one-time download" in line
    assert "no key" in line


def test_a_model_counts_only_when_it_is_whole(tmp_path, monkeypatch):
    model = _small_model(32)
    monkeypatch.setitem(local_brain.MODELS, "fast", model)
    path = local_brain.model_path(model, tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * 16)                  # half a model
    assert local_brain.installed_model(tmp_path) is None
    path.write_bytes(b"\0" * 32)                  # exactly what it should be
    assert local_brain.installed_model(tmp_path) == model


def test_the_installed_line_says_what_it_can_and_cannot_do(tmp_path, monkeypatch):
    model = _small_model(32)
    monkeypatch.setitem(local_brain.MODELS, "fast", model)
    local_brain.model_path(model, tmp_path).parent.mkdir(parents=True, exist_ok=True)
    local_brain.model_path(model, tmp_path).write_bytes(b"\0" * 32)
    assert "runtime is missing" in local_brain.status_line(tmp_path)
    local_brain.server_path(tmp_path).write_bytes(b"exe")
    line = local_brain.status_line(tmp_path)
    assert "no key" in line
    assert "human-level" in line
    assert "cloud key" in line


class _Response:
    """Reads like a real response: the body once, then nothing."""

    def __init__(self, body=b"", headers=None, status=200):
        self._body = body
        self.headers = headers or {}
        self.status = status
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


def test_a_download_that_matches_its_checksum_is_kept(tmp_path, monkeypatch):
    import hashlib

    payload = b"model bytes"
    digest = hashlib.sha256(payload).hexdigest()

    def fake_urlopen(request, timeout=0):
        return _Response(payload, {"Content-Length": str(len(payload))})

    monkeypatch.setattr(local_brain.urllib.request, "urlopen", fake_urlopen)
    target = tmp_path / "m.gguf"
    local_brain.download("https://example.test/m.gguf", target, digest, len(payload))
    assert target.read_bytes() == payload
    assert not (tmp_path / "m.gguf.part").exists()


def test_a_download_that_fails_its_checksum_is_thrown_away(tmp_path, monkeypatch):
    def fake_urlopen(request, timeout=0):
        return _Response(b"tampered", {"Content-Length": "8"})

    monkeypatch.setattr(local_brain.urllib.request, "urlopen", fake_urlopen)
    target = tmp_path / "m.gguf"
    with pytest.raises(ValueError) as error:
        local_brain.download("https://example.test/m.gguf", target, "0" * 64, 8)
    assert "checksum" in str(error.value)
    assert not target.exists()
    assert not (tmp_path / "m.gguf.part").exists()


def test_a_short_download_is_refused(tmp_path, monkeypatch):
    def fake_urlopen(request, timeout=0):
        return _Response(b"short", {"Content-Length": "999"})

    monkeypatch.setattr(local_brain.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(ValueError) as error:
        local_brain.download("https://example.test/m.gguf", tmp_path / "m.gguf", "", 999)
    assert "stopped early" in str(error.value)


def test_the_served_answer_comes_back_trimmed(tmp_path, monkeypatch):
    model = local_brain.MODELS["fast"]
    brain = local_brain.LocalBrain(model=model, base=tmp_path)
    brain.port = 8123
    brain.process = object()                       # pretend it is already running
    seen = {}

    def fake_urlopen(request, timeout=0):
        seen["url"] = request.full_url
        seen["body"] = json.loads(request.data.decode("utf-8"))
        return _Response(json.dumps(
            {"choices": [{"message": {"content": "  Hello, Sir.  "}}]}).encode("utf-8"))

    monkeypatch.setattr(local_brain.urllib.request, "urlopen", fake_urlopen)
    answer = brain.chat("hello", history=[{"role": "user", "content": "earlier"}])
    assert answer == "Hello, Sir."
    assert seen["url"].endswith("/v1/chat/completions")
    assert seen["body"]["messages"][0]["content"] == "earlier"
    assert seen["body"]["messages"][-1]["content"] == "hello"


def test_an_installed_brain_is_reported_as_ready(tmp_path, monkeypatch):
    from app.intelligence import providers

    model = local_brain.MODELS["fast"]
    monkeypatch.setattr(local_brain, "installed_model", lambda base=None: model)
    monkeypatch.setattr(local_brain, "server_installed", lambda base=None: True)
    assert providers.local_brain_ready() is True
    monkeypatch.setattr(local_brain, "server_installed", lambda base=None: False)
    assert providers.local_brain_ready() is False
