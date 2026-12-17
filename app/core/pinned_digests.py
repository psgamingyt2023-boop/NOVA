"""The digests we ship, so an update is checked against something inside NOVA.

A byte count proves a download finished; it does not prove the file is ours. This file
is the other half: a version and the SHA-256 of the installer that version published,
written down at build time by whoever cut the release and travelling inside the app he
already has.

The rule that makes it worth something is that it fails closed. No pinned digest and no
digest published by the release, or a digest that does not match, means nothing runs:
the download is deleted and he is offered the release page instead.
"""
from __future__ import annotations

import re

# version -> sha256 hex of the installer published for that version.
PINNED_SHA256 = {
    "0.17.0": "7e5c27cb7c436748128a1e4770e6a1d897dfd05b2b228079f2263889bc1e6401",
}


def normalize(digest: str) -> str:
    """Accept 'sha256:abc...' or the bare hex, and return lower-case hex."""
    text = str(digest or "").strip().casefold()
    if text.startswith("sha256:"):
        text = text.split(":", 1)[1]
    text = text.strip()
    if not re.fullmatch(r"[0-9a-f]{64}", text):
        return ""
    return text


def pinned(version: str) -> str:
    """The digest we shipped for a version, or empty when we shipped none."""
    return normalize(PINNED_SHA256.get(str(version or "").strip().lstrip("vV"), ""))
