"""Over-the-air updates from his own Firebase bucket, without piling up payloads.

The shape of an update, and the rules that keep it safe:

  * a manifest lists every file of one release with its SHA-256 and size;
  * only files whose hash differs are downloaded, the rest are copied from what is
    already there, so an update is small;
  * the new release is assembled in a fresh folder, then swapped in whole and the
    previous folder kept. Files the new manifest does not list are gone, so ten
    updates leave one release on disk, not ten;
  * if the app fails to start on the new release, `rollback` puts the previous one
    back, and that is the only thing it does;
  * a path outside the release folder, a hash that does not match, or a missing
    file stops the update before anything is swapped.

The credential stays on his PC. Nothing here writes a key anywhere, and the token
it mints lives in memory for the length of one request.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

USER_AGENT = "NOVA/3.0 (Windows desktop assistant)"
MANIFEST_NAME = "manifest.json"
CURRENT_MARKER = "current.json"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/devstorage.read_only"


class OTAError(Exception):
    """An update step failed, in words he can act on."""


@dataclass(frozen=True)
class FileEntry:
    path: str
    sha256: str
    size: int = 0


@dataclass
class Manifest:
    version: str
    files: list
    notes: str = ""
    base_url: str = ""

    def by_path(self) -> dict:
        return {entry.path: entry for entry in self.files}


@dataclass
class Plan:
    download: list = field(default_factory=list)     # FileEntry
    keep: list = field(default_factory=list)         # FileEntry already correct
    prune: list = field(default_factory=list)        # paths in the old release, gone now

    @property
    def bytes_to_fetch(self) -> int:
        return sum(int(entry.size) for entry in self.download)


def _safe_relative(path: str) -> str:
    text = str(path or "").replace("\\", "/").strip()
    if not text or text.startswith("/") or ".." in text.split("/"):
        raise OTAError("The manifest lists a path outside the release folder: %r" % path)
    if ":" in text.split("/")[0]:
        raise OTAError("The manifest lists an absolute path: %r" % path)
    return text


def parse_manifest(payload) -> Manifest:
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", "replace")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError as error:
            raise OTAError("The manifest is not valid JSON (%s)." % error.msg)
    if not isinstance(payload, dict):
        raise OTAError("The manifest is not an object.")
    version = str(payload.get("version", "")).strip()
    if not version:
        raise OTAError("The manifest has no version.")
    raw_files = payload.get("files")
    if not isinstance(raw_files, list) or not raw_files:
        raise OTAError("The manifest lists no files.")
    files = []
    seen = set()
    for item in raw_files:
        if not isinstance(item, dict):
            raise OTAError("A manifest entry is not an object.")
        path = _safe_relative(item.get("path", ""))
        digest = str(item.get("sha256", "")).strip().casefold()
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise OTAError("The manifest has a bad hash for " + path)
        if path in seen:
            raise OTAError("The manifest lists " + path + " twice.")
        seen.add(path)
        files.append(FileEntry(path=path, sha256=digest,
                               size=int(item.get("size") or 0)))
    return Manifest(version=version, files=files,
                    notes=str(payload.get("notes", "")),
                    base_url=str(payload.get("base_url", "")))


def plan_changes(manifest: Manifest, code_dir: Path) -> Plan:
    """What to fetch, what is already right, and what has to go."""
    code_dir = Path(code_dir)
    plan = Plan()
    for entry in manifest.files:
        target = code_dir / entry.path
        if target.is_file():
            try:
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
            except OSError:
                digest = ""
            if digest == entry.sha256:
                plan.keep.append(entry)
                continue
        plan.download.append(entry)
    wanted = {entry.path for entry in manifest.files}
    if code_dir.is_dir():
        for path in code_dir.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(code_dir).as_posix()
            if relative in (CURRENT_MARKER,) or relative.startswith("_"):
                continue
            if relative not in wanted:
                plan.prune.append(relative)
    return plan


def _default_fetch(url: str, destination: Path, token: Optional[str]) -> None:
    headers = {"User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response, \
            destination.open("wb") as handle:
        while True:
            chunk = response.read(1024 * 256)
            if not chunk:
                break
            handle.write(chunk)


def apply_release(manifest: Manifest, code_dir: Path,
                  fetch: Optional[Callable[[str, Path, Optional[str]], None]] = None,
                  token: Optional[str] = None,
                  progress: Optional[Callable[[str, int, int], None]] = None,
                  staging: Optional[Path] = None) -> Plan:
    """Build the release in a fresh folder, then swap it in and keep the old one."""
    code_dir = Path(code_dir)
    fetch = fetch or _default_fetch
    staging = Path(staging) if staging else code_dir.parent / (code_dir.name + ".staging")
    previous = code_dir.parent / (code_dir.name + ".previous")
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)

    plan = plan_changes(manifest, code_dir)
    total = len(manifest.files)
    done = 0
    for entry in manifest.files:
        target = staging / entry.path
        target.parent.mkdir(parents=True, exist_ok=True)
        source = code_dir / entry.path
        if entry in plan.keep and source.is_file():
            shutil.copy2(source, target)
        else:
            url = entry_url(manifest, entry)
            partial = target.with_suffix(target.suffix + ".part")
            try:
                fetch(url, partial, token)
            except Exception as error:                         # noqa: BLE001
                shutil.rmtree(staging, ignore_errors=True)
                raise OTAError("Could not download %s (%s). Nothing was changed."
                               % (entry.path, type(error).__name__))
            digest = hashlib.sha256(partial.read_bytes()).hexdigest()
            if digest != entry.sha256:
                partial.unlink(missing_ok=True)
                shutil.rmtree(staging, ignore_errors=True)
                raise OTAError("The downloaded %s did not match its hash. Nothing was "
                               "changed." % entry.path)
            os.replace(partial, target)
        done += 1
        if progress:
            progress(entry.path, done, total)

    (staging / CURRENT_MARKER).write_text(
        json.dumps({"version": manifest.version, "installed_at": time.time(),
                    "notes": manifest.notes}, indent=2), encoding="utf-8")

    # Swap: old release aside, new release in, so a crash between the two steps
    # leaves either the old one or the new one, never half of each.
    if previous.exists():
        shutil.rmtree(previous, ignore_errors=True)
    if code_dir.exists():
        os.replace(code_dir, previous)
    os.replace(staging, code_dir)
    return plan


def rollback(code_dir: Path) -> bool:
    """Put the previous release back. False when there is nothing to go back to."""
    code_dir = Path(code_dir)
    previous = code_dir.parent / (code_dir.name + ".previous")
    if not previous.is_dir():
        return False
    broken = code_dir.parent / (code_dir.name + ".broken")
    if broken.exists():
        shutil.rmtree(broken, ignore_errors=True)
    if code_dir.exists():
        os.replace(code_dir, broken)
    os.replace(previous, code_dir)
    return True


def installed_version(code_dir: Path) -> str:
    try:
        data = json.loads((Path(code_dir) / CURRENT_MARKER).read_text(encoding="utf-8"))
        return str(data.get("version", ""))
    except Exception:                                          # noqa: BLE001
        return ""


def entry_url(manifest: Manifest, entry: FileEntry) -> str:
    base = manifest.base_url.strip()
    if not base:
        raise OTAError("The manifest has no base_url, so NOVA cannot find its files.")
    if not base.endswith("/"):
        base += "/"
    return base + urllib.parse.quote(entry.path)


# -- the credential, on his PC only ----------------------------------------
def service_account_token(account: dict, timeout: int = 20) -> str:
    """A short-lived access token from a service-account JSON, in memory only."""
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
    except Exception:                                          # noqa: BLE001
        raise OTAError("The signing library is missing, so the bucket cannot be read.")
    client_email = str(account.get("client_email", "")).strip()
    private_key = str(account.get("private_key", "")).replace("\\n", "\n").strip()
    if not client_email or "PRIVATE KEY" not in private_key:
        raise OTAError("That service-account file is missing its email or its key.")
    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT"}
    claims = {"iss": client_email, "scope": SCOPE, "aud": TOKEN_URL,
              "iat": now, "exp": now + 3600}
    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")
    signing_input = (b64(json.dumps(header).encode()) + "." +
                     b64(json.dumps(claims).encode())).encode("ascii")
    try:
        key = serialization.load_pem_private_key(private_key.encode(), password=None)
        signature = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    except Exception as error:                                 # noqa: BLE001
        raise OTAError("The service-account key could not be used (%s)."
                       % type(error).__name__)
    assertion = signing_input.decode() + "." + b64(signature)
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": assertion}).encode()
    request = urllib.request.Request(
        TOKEN_URL, data=body, headers={"Content-Type": "application/x-www-form-urlencoded",
                                       "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read(65536).decode("utf-8"))
    except Exception as error:                                 # noqa: BLE001
        raise OTAError("Google refused the token request (%s)." % type(error).__name__)
    token = str(payload.get("access_token", ""))
    if not token:
        raise OTAError("Google returned no access token.")
    return token
