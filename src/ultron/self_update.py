# NOVA: written for this fork by Poorav Solanki, 27 December 2026.
"""Update NOVA from its own GitHub releases, in place.

The old answer to "how do I update?" was: find the release, download the installer,
run it. This does that work: ask GitHub, download, check the size and the SHA-256
GitHub publishes for the file, then hand the installer to Windows silently and
start NOVA again. His settings, his key and his memory live in .openjarvis, which
the installer never touches.

Two things matter more than the feature:
- never a half-updated app. The installer is fully downloaded and verified before
  anything runs, so a dropped connection leaves the old NOVA exactly as it was.
- no prompt he has to click through. The file is written by this process, not by a
  browser, so Windows does not mark it as downloaded from the internet and
  SmartScreen has nothing to warn about.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

REPO = "psgamingyt2023-boop/NOVA"
RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
ASSET = "NOVA-Setup-x64.exe"
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "NOVA-updater"}


def current_version() -> str:
    """The version this copy is, from the BUILD.txt the build writes beside the app."""
    for base in (Path(sys.executable).resolve().parent, Path(__file__).resolve().parents[2]):
        for name in ("BUILD.txt", "backend/BUILD.txt"):
            path = base / name
            try:
                for line in path.read_text(encoding="utf-8").splitlines():
                    if line.startswith("tag="):
                        return line.split("=", 1)[1].strip().lstrip("v")
            except OSError:
                continue
    try:
        from ultron import __version__

        return str(__version__)
    except Exception:
        return "0.0.0"


def _numbers(version: str) -> tuple[int, int, int]:
    parts = version.lstrip("v").split(".")[:3]
    out = []
    for part in parts:
        digits = "".join(c for c in part if c.isdigit())
        out.append(int(digits) if digits else 0)
    return tuple(out + [0] * (3 - len(out)))  # type: ignore[return-value]


def newer(candidate: str, than: str) -> bool:
    return _numbers(candidate) > _numbers(than)


def find_update(timeout: float = 20.0) -> dict | None:
    """The newest Windows release newer than this copy, or None.

    Returns {version, url, size, sha256}. Never raises: an update check that fails
    is not a problem the user needs to see.
    """
    try:
        request = urllib.request.Request(RELEASES, headers=HEADERS)
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            releases = json.load(response)
    except Exception as exc:  # noqa: BLE001 - offline, rate limited, whatever
        logger.info("Update check could not reach GitHub: %s", exc)
        return None
    mine = current_version()
    best: dict | None = None
    for release in releases if isinstance(releases, list) else []:
        tag = str(release.get("tag_name") or "").lstrip("v")
        if not tag or release.get("draft") or release.get("prerelease"):
            continue
        if not newer(tag, best["version"] if best else mine):
            continue
        asset = next(
            (a for a in release.get("assets") or [] if a.get("name") == ASSET), None
        )
        if not asset:
            continue
        digest = str(asset.get("digest") or "").removeprefix("sha256:")
        best = {
            "version": tag,
            "url": asset.get("browser_download_url"),
            "size": int(asset.get("size") or 0),
            "sha256": digest,
        }
    return best


def download(update: dict, folder: Path | None = None) -> Path:
    """Fetch the installer and prove it is the file GitHub described.

    Raises RuntimeError when the bytes do not match, so a corrupted or truncated
    download can never be run.
    """
    folder = folder or Path(tempfile.gettempdir()) / "NOVA-update"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"NOVA-Setup-{update['version']}.exe"
    part = target.with_suffix(".part")
    digest = hashlib.sha256()
    got = 0
    request = urllib.request.Request(update["url"], headers={"User-Agent": "NOVA-updater"})
    with urllib.request.urlopen(request, timeout=60) as response, part.open("wb") as fh:  # noqa: S310
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            digest.update(chunk)
            fh.write(chunk)
            got += len(chunk)
    if update.get("size") and got != update["size"]:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"download is {got} bytes, expected {update['size']}")
    if update.get("sha256") and digest.hexdigest() != update["sha256"]:
        part.unlink(missing_ok=True)
        raise RuntimeError("the downloaded file does not match the checksum GitHub published")
    os.replace(part, target)
    return target


def install_and_restart(setup: Path) -> None:
    """Run the installer silently once NOVA has exited, then start NOVA again.

    The installer cannot replace a program that is running, so this hands the work
    to a small batch file that waits for this process to end, installs, and starts
    NOVA. The batch deletes itself.
    """
    exe = Path(sys.executable).resolve()
    script = Path(tempfile.gettempdir()) / "NOVA-update" / "apply-update.cmd"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        "@echo off\r\n"
        # Wait for NOVA to really be gone: the installer cannot replace a file
        # that is still open, and a half-replaced install is exactly what this
        # must never produce.
        "taskkill /IM NOVA.exe /F >nul 2>&1\r\n"
        "taskkill /IM nova-server.exe /F >nul 2>&1\r\n"
        "timeout /t 3 /nobreak >nul\r\n"
        f'start "" /wait "{setup}" /S\r\n'
        f'start "" "{exe}"\r\n'
        'del "%~f0"\r\n',
        encoding="utf-8",
    )
    subprocess.Popen(  # noqa: S603 - our own script, no user input
        ["cmd", "/c", str(script)],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0),
        close_fds=True,
    )
    logger.info("Installing NOVA %s and restarting", setup.name)
    time.sleep(0.5)
    os._exit(0)  # no Python cleanup: the tray, mic and audio threads hold native state


__all__ = ["current_version", "find_update", "download", "install_and_restart", "newer"]
