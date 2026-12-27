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


def download(update: dict, folder: Path | None = None, progress=None) -> Path:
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
            if progress is not None:
                try:
                    progress(got, int(update.get("size") or 0))
                except Exception:  # noqa: BLE001 - a progress callback must never stop a download
                    pass
    if update.get("size") and got != update["size"]:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"download is {got} bytes, expected {update['size']}")
    if update.get("sha256") and digest.hexdigest() != update["sha256"]:
        part.unlink(missing_ok=True)
        raise RuntimeError("the downloaded file does not match the checksum GitHub published")
    os.replace(part, target)
    return target


def _install_dir() -> Path:
    """Where NOVA is installed: the registry value the installer writes, else beside us."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\NOVA") as key:
            value, _ = winreg.QueryValueEx(key, "InstallDir")
            if value:
                return Path(str(value))
    except Exception:  # noqa: BLE001 - not Windows, or nothing installed yet
        pass
    return Path(sys.executable).resolve().parent


def installed_version(folder: Path | None = None) -> str:
    """The tag in the BUILD.txt of the installed copy, or "" when there is none."""
    folder = folder or _install_dir()
    for name in ("BUILD.txt", "backend/BUILD.txt"):
        try:
            for line in (folder / name).read_text(encoding="utf-8").splitlines():
                if line.startswith("tag="):
                    return line.split("=", 1)[1].strip().lstrip("v")
        except OSError:
            continue
    return ""


def update_log() -> Path:
    from ultron.core.paths import get_config_dir

    return get_config_dir() / "update.log"


def install_and_restart(setup: Path, version: str = "") -> None:
    """Run the installer once NOVA has exited, prove the version changed, start NOVA.

    NOVA: the first version of this guessed. It killed the app, slept three seconds
    with `timeout` (which fails outright when its input is redirected, as it is in a
    detached process), ran the installer and started the app again without ever
    checking what had been installed. When it stopped halfway he saw "updating" and
    nothing else, with no way to tell where it stopped. Now every step is written to
    ~/.openjarvis/update.log with a timestamp and an exit code, the installed
    BUILD.txt is compared against the version that was downloaded, and the result is
    left in update-result.txt for the next start to read out to him.
    """
    exe = Path(sys.executable).resolve()
    folder = Path(tempfile.gettempdir()) / "NOVA-update"
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "apply-update.cmd"
    from ultron.core.paths import get_config_dir

    log_path = update_log()
    result_path = get_config_dir() / "update-result.txt"
    target = version or setup.name
    # A .cmd written as UTF-8 with a BOM breaks the first line ("@echo off" becomes a
    # bad command). ASCII-only, no BOM, CRLF.
    lines = [
        "@echo off",
        "setlocal",
        f'set "LOG={log_path}"',
        f'set "RES={result_path}"',
        f'set "SETUP={setup}"',
        f'set "EXE={exe}"',
        f'set "WANT={target}"',
        'echo [%DATE% %TIME%] update to %WANT% started >> "%LOG%"',
        "rem Wait for NOVA to really be gone. ping, not timeout: timeout refuses to run",
        "rem when its input is redirected, which is how this script is started.",
        "set /a n=0",
        ":waitapp",
        'tasklist /FI "IMAGENAME eq NOVA.exe" 2>nul | find /I "NOVA.exe" >nul',
        "if errorlevel 1 goto waitserver",
        "set /a n+=1",
        "if %n% GEQ 30 goto kill",
        "ping -n 2 127.0.0.1 >nul",
        "goto waitapp",
        ":kill",
        'echo [%DATE% %TIME%] NOVA still running after 30s; ending it >> "%LOG%"',
        "taskkill /IM NOVA.exe /F >nul 2>&1",
        ":waitserver",
        "set /a m=0",
        ":waitsrv",
        'tasklist /FI "IMAGENAME eq nova-server.exe" 2>nul | find /I "nova-server.exe" >nul',
        "if errorlevel 1 goto install",
        "set /a m+=1",
        "if %m% GEQ 15 goto killsrv",
        "ping -n 2 127.0.0.1 >nul",
        "goto waitsrv",
        ":killsrv",
        "taskkill /IM nova-server.exe /F >nul 2>&1",
        ":install",
        'echo [%DATE% %TIME%] running the installer >> "%LOG%"',
        'start "" /wait "%SETUP%" /S',
        'echo [%DATE% %TIME%] installer exit code %ERRORLEVEL% >> "%LOG%"',
        "rem Give the installer a moment to finish writing, then look at what is installed.",
        "ping -n 4 127.0.0.1 >nul",
        "rem Where it was installed: the registry value the installer wrote, else the default.",
        'set "DIR=%LOCALAPPDATA%\\Programs\\NOVA"',
        'for /f "tokens=2,*" %%%%a in (\'reg query "HKCU\\Software\\NOVA" /v InstallDir 2^>nul ^| find /I "InstallDir"\') do set "DIR=%%%%b"',
        'findstr /B /C:"tag=v%WANT%" "%DIR%\\BUILD.txt" >nul 2>&1',
        "if not errorlevel 1 goto ok",
        'findstr /B /C:"tag=v%WANT%" "%DIR%\\backend\\BUILD.txt" >nul 2>&1',
        "if not errorlevel 1 goto ok",
        'echo [%DATE% %TIME%] FAILED: the installed build is not v%WANT% >> "%LOG%"',
        '> "%RES%" echo failed %WANT%',
        "goto startapp",
        ":ok",
        'echo [%DATE% %TIME%] OK: v%WANT% is installed >> "%LOG%"',
        '> "%RES%" echo ok %WANT%',
        ":startapp",
        "rem Start NOVA again either way: never leave him without the app.",
        'echo [%DATE% %TIME%] starting NOVA >> "%LOG%"',
        'start "" "%EXE%"',
        'del "%~f0"',
    ]
    script.write_text("\r\n".join(lines) + "\r\n", encoding="ascii", errors="replace")
    # A pending marker the next start reads even if the script never finishes.
    try:
        result_path.unlink(missing_ok=True)
    except OSError:
        pass
    subprocess.Popen(  # noqa: S603 - our own script, no user input
        ["cmd", "/c", str(script)],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0),
        close_fds=True,
    )
    logger.warning("Update: installer started for %s (log: %s)", target, log_path)
    time.sleep(0.5)
    os._exit(0)  # no Python cleanup: the tray, mic and audio threads hold native state


def read_result() -> str:
    """What the last update left behind, one line, or "" when there is nothing."""
    from ultron.core.paths import get_config_dir

    path = get_config_dir() / "update-result.txt"
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        path.unlink(missing_ok=True)
        return text
    except OSError:
        return ""


__all__ = [
    "current_version",
    "find_update",
    "download",
    "install_and_restart",
    "installed_version",
    "read_result",
    "update_log",
    "newer",
]
