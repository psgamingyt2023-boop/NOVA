"""Get the newest published NOVA without losing anything he has.

What an update touches: the program files. What it never touches: his memories,
his learned profile, his models, his settings, his keys. Those live in
%LOCALAPPDATA%\\NOVA and in the Windows credential vault, not in the install
folder, so the installer replaces the program and leaves his data where it is.

The steps are deliberately boring: read the latest published release, compare the
version, download the installer, check the byte count, then hand it to Windows
with Inno Setup's silent flags. Any failure says exactly which step failed and
nothing is installed.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

REPO = "psgamingyt2023-boop/NOVA"
LATEST_URL = "https://api.github.com/repos/%s/releases/latest" % REPO
ASSET_NAME = "NOVA-Setup-x64.exe"
USER_AGENT = "NOVA/3.0 (Windows desktop assistant)"


class UpdateError(Exception):
    """A step of the update failed, named in words he can act on."""


@dataclass
class Release:
    tag: str
    name: str
    url: str
    size: int
    published: str = ""
    # What the release says changed. Shown before he agrees, so "update" is a
    # decision about something rather than a leap.
    notes: str = ""
    # The SHA-256 GitHub reports for the uploaded asset, as "sha256:<hex>". Empty
    # when the release publishes none, which means nothing runs automatically.
    digest: str = ""

    @property
    def version(self) -> str:
        return self.tag.lstrip("vV")


def version_tuple(text: str) -> tuple:
    parts = []
    for piece in str(text or "").lstrip("vV").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def is_newer(remote: str, current: str) -> bool:
    return version_tuple(remote) > version_tuple(current)


def latest_release(timeout: int = 15) -> Release:
    request = urllib.request.Request(
        LATEST_URL, headers={"User-Agent": USER_AGENT,
                             "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read(2 * 1024 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise UpdateError("GitHub answered %s when asked for the latest build."
                          % error.code)
    except Exception as error:                                 # noqa: BLE001
        raise UpdateError("The update check could not reach GitHub (%s)."
                          % type(error).__name__)
    assets = data.get("assets") or []
    for asset in assets:
        if str(asset.get("name", "")) == ASSET_NAME:
            return Release(tag=str(data.get("tag_name", "")),
                           name=str(data.get("name", "")),
                           url=str(asset.get("browser_download_url", "")),
                           size=int(asset.get("size") or 0),
                           published=str(data.get("published_at", "")),
                           notes=release_notes(data.get("body", "")),
                           digest=str(asset.get("digest") or ""))
    raise UpdateError("The latest release has no %s yet." % ASSET_NAME)


def release_notes(body: str, limit: int = 1200) -> str:
    """The release body, trimmed to what fits in a dialog, without the boilerplate."""
    text = str(body or "").replace("\r\n", "\n").strip()
    if not text:
        return ""
    keep = []
    for line in text.split("\n"):
        stripped = line.strip()
        # The first paragraph of every release is the same build note; the changes
        # are what he is deciding about.
        if stripped.lower().startswith("windows installer for nova"):
            continue
        if stripped.lower().startswith("with python 3.12"):
            continue
        keep.append(line.rstrip())
    text = "\n".join(keep).strip()
    if len(text) > limit:
        text = text[:limit].rsplit("\n", 1)[0].rstrip() + "\n..."
    return text


def update_prompt(release: Release, current: str) -> str:
    """Exactly what he is shown before an update is downloaded."""
    lines = ["Build " + release.tag + " is out. You have " + current + "."]
    if release.size:
        lines.append("Download size: %.1f MB." % (release.size / (1024.0 * 1024.0)))
    if release.notes:
        lines.append("")
        lines.append("What changed:")
        lines.append(release.notes)
    lines.append("")
    lines.append(data_survives_note())
    lines.append("")
    lines.append("Download it and install now?")
    return "\n".join(lines)


def expected_digest(release: Release) -> str:
    """The digest this download has to match: ours first, then the release's own.

    A pinned digest inside the app is the stronger of the two, because it was written
    down when the release was cut rather than read from the same place the file comes
    from. Either one is a real check; neither existing means there is no check at all.
    """
    from app.core import pinned_digests

    return pinned_digests.pinned(release.version) or pinned_digests.normalize(release.digest)


def verify_download(path: Path, release: Release) -> str:
    """Check the bytes on disk against the digest, and refuse when there is none.

    Returns the verified hex digest. Raises UpdateError on a mismatch, on a missing
    digest, or when the file cannot be read, and deletes the file in those cases: a
    file that failed a check does not stay on disk to be run by hand later.
    """
    path = Path(path)
    expected = expected_digest(release)
    if not expected:
        path.unlink(missing_ok=True)
        raise UpdateError(
            "This build publishes no digest, so NOVA will not run it for you. Open the "
            "release page and install it yourself if you want it.")
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        path.unlink(missing_ok=True)
        raise UpdateError("The downloaded file could not be read back (%s), so it was "
                          "deleted." % (error.strerror or type(error).__name__))
    if digest != expected:
        path.unlink(missing_ok=True)
        raise UpdateError(
            "The download does not match the digest for this build, so it was deleted "
            "and nothing was run. Download it from the release page yourself if you "
            "trust it.")
    return digest


def download_installer(release: Release, destination: Path,
                       progress: Optional[Callable[[int, int], None]] = None,
                       timeout: int = 60) -> Path:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(".part")
    request = urllib.request.Request(release.url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            total = int(response.headers.get("Content-Length") or release.size or 0)
            done = 0
            with partial.open("wb") as handle:
                while True:
                    chunk = response.read(1024 * 256)
                    if not chunk:
                        break
                    handle.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
    except Exception as error:                                 # noqa: BLE001
        partial.unlink(missing_ok=True)
        raise UpdateError("The download stopped: %s." % type(error).__name__)
    if release.size and partial.stat().st_size != release.size:
        size = partial.stat().st_size
        partial.unlink(missing_ok=True)
        raise UpdateError("The download was the wrong size (%d of %d bytes), so it was "
                          "thrown away." % (size, release.size))
    # Size only says the transfer finished. The digest says the bytes are the ones we
    # published, and nothing runs without it.
    verify_download(partial, release)
    os.replace(partial, destination)
    return destination


def install_command(installer: Path) -> list:
    """Inno Setup flags: no questions, keep his data, restart NOVA afterwards."""
    return [str(installer), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS",
            "/NORESTART"]


def apply_update(installer: Path, verified_digest: str = "") -> bool:
    """Hand a verified installer to Windows. Refuses anything not checked.

    The digest is the proof that this is the file we published. It is passed in rather
    than assumed, so there is no code path that runs an installer nobody verified.
    """
    installer = Path(installer)
    from app.core import pinned_digests

    if not pinned_digests.normalize(verified_digest):
        raise UpdateError("That installer was not verified against its digest, so NOVA "
                          "did not run it.")
    if not installer.is_file():
        raise UpdateError("The installer file is missing.")
    if sys.platform != "win32":
        raise UpdateError("Updates install on Windows only.")
    try:
        subprocess.Popen(install_command(installer), close_fds=True)
        return True
    except OSError as error:
        raise UpdateError("The installer could not be started (%s)." % error.strerror)


def data_survives_note() -> str:
    return ("Memories, your learned profile, the models and your settings live in your "
            "Windows profile, not in the program folder, so they are not touched by an "
            "update.")
