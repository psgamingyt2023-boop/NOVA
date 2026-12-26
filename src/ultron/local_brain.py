# NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
"""The local brain: Ollama, downloaded only when he asks for it.

NOVA runs on a cloud provider (NVIDIA first). Ollama is the offline fallback, and it is
1.8 GB, so it is not in the installer and never starts on its own. When he asks for it,
this module fetches it into a temporary file, checks it, unpacks it into a temporary
directory and only then moves it into place - so an interrupted download can never leave
a half-unpacked brain behind, and a failed attempt costs nothing but the bytes.

Everything here says what it is doing and how big the thing is, because a silent 1.8 GB
download is indistinguishable from a hang.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ultron.core.paths import get_config_dir

URL = "https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip"
ABOUT_MB = 1800  # what the download is, near enough to tell him before he starts
MIN_BYTES = 200 * 1024 * 1024  # anything smaller than this is not a real archive
Say = Callable[[str], None]


def install_dir() -> Path:
    return get_config_dir() / "local-brain"


def ollama_exe(root: Path | None = None) -> Path | None:
    """The local brain's ollama.exe, when a complete one is installed."""
    base = root or install_dir()
    for candidate in (base / "ollama.exe", base / "bin" / "ollama.exe"):
        if candidate.is_file() and candidate.stat().st_size > 1024 * 1024:
            return candidate
    return None


def installed(root: Path | None = None) -> bool:
    return ollama_exe(root) is not None


@dataclass
class Result:
    ok: bool
    message: str
    exe: Path | None = None


def _human(n: int) -> str:
    return f"{n / 2**20:.0f} MB" if n < 2**30 else f"{n / 2**30:.1f} GB"


def download(
    *,
    root: Path | None = None,
    url: str = URL,
    say: Say = print,
    fetch: Callable[[str, Path], int] | None = None,
) -> Result:
    """Fetch, check, unpack and install the local brain. Safe to run twice."""
    base = root or install_dir()
    if installed(base):
        exe = ollama_exe(base)
        return Result(True, f"The local brain is already installed at {exe}.", exe)

    say(f"Local brain: Ollama for Windows, about {ABOUT_MB / 1000:.1f} GB.")
    say("Downloading to a temporary file first; nothing is unpacked until it is whole.")
    base.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(base.parent), prefix="local-brain-", suffix=".zip")
    os.close(fd)
    archive = Path(tmp_name)
    staging: Path | None = None
    try:
        size = (fetch or _curl)(url, archive)
        if size < MIN_BYTES:
            return Result(False, f"The download was only {_human(size)}, so it is incomplete.")
        say(f"Downloaded {_human(size)}. Checking the archive...")
        if not _looks_like_zip(archive):
            return Result(False, "That file is not a zip archive; nothing was unpacked.")
        say("Unpacking into a temporary folder...")
        staging = Path(tempfile.mkdtemp(dir=str(base.parent), prefix="local-brain-unpack-"))
        with zipfile.ZipFile(archive) as zf:
            bad = zf.testzip()
            if bad is not None:
                return Result(False, f"The archive is damaged ({bad}); nothing was unpacked.")
            zf.extractall(staging)
        exe = _find_exe(staging)
        if exe is None:
            return Result(False, "The archive had no ollama.exe in it; nothing was installed.")
        if base.exists():
            shutil.rmtree(base)
        staging.rename(base)  # one move: either the whole brain is there, or none of it
        staging = None
        found = ollama_exe(base)
        say(f"Local brain installed: {found}.")
        return Result(True, "The local brain is installed.", found)
    except OSError as e:
        return Result(False, f"The download failed: {e}")
    finally:
        archive.unlink(missing_ok=True)
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)


def _find_exe(root: Path) -> Path | None:
    for candidate in (root / "ollama.exe", root / "bin" / "ollama.exe"):
        if candidate.is_file():
            return candidate
    for candidate in root.rglob("ollama.exe"):
        return candidate
    return None


def _looks_like_zip(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            head = f.read(4)
    except OSError:
        return False
    return head[:2] == b"PK"


def _curl(url: str, dest: Path) -> int:
    """Download with the system curl, resuming a partial file. Returns the size."""
    import subprocess
    import sys

    subprocess.run(  # noqa: S603 - a fixed URL and a temp path, no shell
        [
            "curl",
            "-fL",
            "--retry",
            "3",
            "--retry-delay",
            "5",
            "-C",
            "-",
            "-o",
            str(dest),
            url,
        ],
        check=True,
        stdout=sys.stderr,
        stderr=sys.stderr,
    )
    return dest.stat().st_size
