# NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
"""The local brain is downloaded only when asked, and never half-installed."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from ultron import local_brain


def _make_zip(path: Path, *, with_exe: bool = True, corrupt: bool = False) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        if with_exe:
            zf.writestr("ollama.exe", b"MZ" + b"0" * (2 * 1024 * 1024))
        zf.writestr("README.txt", "ollama")
    if corrupt:
        data = bytearray(path.read_bytes())
        data[len(data) // 2] ^= 0xFF  # flip a byte inside the archive
        path.write_bytes(bytes(data))


def _fetch_from(tmp_path: Path, *, with_exe=True, corrupt=False, fake_size=None):
    def fetch(url: str, dest: Path) -> int:
        _make_zip(dest, with_exe=with_exe, corrupt=corrupt)
        if fake_size is not None:
            return fake_size
        return dest.stat().st_size

    return fetch


def test_installs_when_the_archive_is_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(local_brain, "MIN_BYTES", 1024)
    said: list[str] = []
    result = local_brain.download(
        root=tmp_path / "local-brain", say=said.append, fetch=_fetch_from(tmp_path)
    )
    assert result.ok, result.message
    assert local_brain.installed(tmp_path / "local-brain")
    assert any("temporary file" in line for line in said)


def test_a_short_download_installs_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(local_brain, "MIN_BYTES", 10 * 1024 * 1024)
    result = local_brain.download(
        root=tmp_path / "local-brain", say=lambda _m: None, fetch=_fetch_from(tmp_path)
    )
    assert not result.ok
    assert "incomplete" in result.message
    assert not (tmp_path / "local-brain").exists()
    assert not list(tmp_path.glob("local-brain-*.zip"))  # the temp file is cleaned up


def test_a_damaged_archive_installs_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(local_brain, "MIN_BYTES", 1024)
    result = local_brain.download(
        root=tmp_path / "local-brain",
        say=lambda _m: None,
        fetch=_fetch_from(tmp_path, corrupt=True),
    )
    assert not result.ok
    assert not (tmp_path / "local-brain").exists()
    assert not list(tmp_path.glob("local-brain-unpack-*"))


def test_an_archive_without_ollama_installs_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(local_brain, "MIN_BYTES", 1024)
    result = local_brain.download(
        root=tmp_path / "local-brain",
        say=lambda _m: None,
        fetch=_fetch_from(tmp_path, with_exe=False, fake_size=5 * 1024 * 1024),
    )
    assert not result.ok
    assert "no ollama.exe" in result.message
    assert not (tmp_path / "local-brain").exists()


def test_running_it_twice_keeps_the_installed_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(local_brain, "MIN_BYTES", 1024)
    root = tmp_path / "local-brain"
    first = local_brain.download(root=root, say=lambda _m: None, fetch=_fetch_from(tmp_path))
    assert first.ok
    exe = local_brain.ollama_exe(root)

    def must_not_run(url: str, dest: Path) -> int:
        raise AssertionError("it downloaded again although the brain is installed")

    second = local_brain.download(root=root, say=lambda _m: None, fetch=must_not_run)
    assert second.ok
    assert second.exe == exe


def test_a_failed_download_leaves_the_installed_copy_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(local_brain, "MIN_BYTES", 1024)
    root = tmp_path / "local-brain"
    assert local_brain.download(root=root, say=lambda _m: None, fetch=_fetch_from(tmp_path)).ok
    exe = local_brain.ollama_exe(root)

    def broken(url: str, dest: Path) -> int:
        raise OSError("connection reset")

    result = local_brain.download(root=root, say=lambda _m: None, fetch=broken)
    assert result.ok  # still installed from before
    assert local_brain.ollama_exe(root) == exe
