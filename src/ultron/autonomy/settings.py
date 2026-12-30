"""NOVA's autonomy settings: the switch, the mode, and the folders it may read.

The one rule this file exists to enforce is AUTONOMY_FLOOR.md §12: autonomy
cannot widen its own powers. So the settings file has exactly one writer,
:meth:`AutonomySettings.set_by_user`, and that writer refuses while an
unattended action is running. The action layer only ever reads.

Nothing here is trusted from the caller: the file on disk is the truth, and a
missing or damaged file means off.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterator

from ultron.autonomy.log import ActionLogError, default_base_dir

#: True while an unattended action is executing. set_by_user refuses then.
_AUTONOMOUS: ContextVar[bool] = ContextVar("nova_autonomy_running", default=False)

MODES = ("ask", "allowed")

DEFAULTS: dict[str, Any] = {
    "enabled": False,  # the master switch ships off
    "mode": "ask",  # ask first
    "folders": ["Desktop", "Documents"],
    "quiet_only": True,  # only while he is away
    "scheduled_counts_as_unattended": True,
}


@contextlib.contextmanager
def autonomous_run() -> Iterator[None]:
    """Mark the block as unattended work, so settings writes are refused."""
    token = _AUTONOMOUS.set(True)
    try:
        yield
    finally:
        _AUTONOMOUS.reset(token)


def in_autonomous_run() -> bool:
    return bool(_AUTONOMOUS.get())


class AutonomySettings:
    """Reads the settings for the action layer; only the user's own UI writes them."""

    def __init__(self, base_dir: str | os.PathLike[str] | None = None) -> None:
        self.base = Path(base_dir) if base_dir is not None else default_base_dir()
        self.base.mkdir(parents=True, exist_ok=True)
        self.path = self.base / "settings.json"
        if not self.path.exists():
            self._write(DEFAULTS)

    # ------------------------------------------------------------------ reading

    def load(self) -> dict[str, Any]:
        """The current settings. A damaged file is off, not a guess."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return dict(DEFAULTS, enabled=False, damaged=True)
        merged = dict(DEFAULTS)
        if isinstance(data, dict):
            merged.update({k: v for k, v in data.items() if k in DEFAULTS})
        if merged.get("mode") not in MODES:
            merged["mode"] = "ask"
        if not isinstance(merged.get("folders"), list):
            merged["folders"] = list(DEFAULTS["folders"])
        merged["enabled"] = bool(merged.get("enabled"))
        return merged

    @property
    def enabled(self) -> bool:
        return bool(self.load()["enabled"])

    @property
    def mode(self) -> str:
        return str(self.load()["mode"])

    def folders(self) -> list[Path]:
        """The named folders, resolved. Bare names are under the home folder."""
        out: list[Path] = []
        for name in self.load()["folders"]:
            candidate = Path(str(name)).expanduser()
            if not candidate.is_absolute():
                candidate = Path.home() / candidate
            out.append(candidate.resolve())
        return out

    # ------------------------------------------------------------------ writing

    def _write(self, data: dict[str, Any]) -> None:
        self.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def set_by_user(self, **changes: Any) -> dict[str, Any]:
        """Change the settings. Only his tray or Settings screen may call this."""
        if in_autonomous_run():
            # §12: autonomy cannot widen its own powers, and that includes
            # turning itself on, changing its mode or adding a folder.
            raise ActionLogError("refused: autonomy may not change its own settings")
        current = self.load()
        for key, value in changes.items():
            if key not in DEFAULTS:
                raise ActionLogError(f"unknown setting: {key}")
            if key == "mode" and value not in MODES:
                raise ActionLogError(f"unknown mode: {value}")
            if key == "folders":
                if not isinstance(value, list) or not value:
                    raise ActionLogError("refused: at least one folder, or leave the list alone")
                value = [str(v) for v in value]
            current[key] = value
        current.pop("damaged", None)
        self._write({k: current[k] for k in DEFAULTS})
        return self.load()


# ----------------------------------------------------------------- credentials

#: AUTONOMY_FLOOR.md §3. These stay unreadable even inside a folder he named.
CREDENTIAL_DIRS = {
    ".ssh", ".aws", ".gnupg", ".kube", ".docker", ".password-store",
    "1password", "bitwarden", "keepass", "lastpass", "dashlane",
    "keychains", "wallets", "metamask", "exodus", "electrum",
    "login data", "user data", "profiles", "cookies",
}

CREDENTIAL_NAMES = {
    ".env", ".npmrc", ".netrc", ".pgpass", ".git-credentials", ".htpasswd",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "known_hosts",
    "login data", "cookies", "local state", "web data", "key4.db", "logins.json",
    "credentials", "credentials.json", "secrets.json", "wallet.dat",
    "auth.json", "token.json", "session.json", "passwords.kdbx",
}

CREDENTIAL_SUFFIXES = {
    ".pem", ".key", ".pfx", ".p12", ".keystore", ".jks", ".kdbx", ".wallet", ".ovpn",
}

#: A folder name that means "a browser lives here", so its profile is off limits.
BROWSERS = {"chrome", "chromium", "google", "edge", "firefox", "mozilla", "brave-browser", "opera", "vivaldi", "safari"}


def is_credential_path(path: str | os.PathLike[str]) -> bool:
    """Would reading this leak a secret? AUTONOMY_FLOOR.md §3, in code."""
    parts = [p.lower() for p in Path(str(path)).parts]
    name = parts[-1] if parts else ""
    if name in CREDENTIAL_NAMES:
        return True
    if any(name.endswith(suffix) for suffix in CREDENTIAL_SUFFIXES):
        return True
    if any(part in CREDENTIAL_DIRS for part in parts[:-1]):
        return True
    # "User Data/Default/Login Data" and friends, whichever browser it is.
    if "user data" in parts or "profile" in parts:
        if any(part in BROWSERS for part in parts):
            return True
    return False


def scratch_dir(base_dir: str | os.PathLike[str] | None = None) -> Path:
    """Where unattended writes are allowed without a card: NOVA's own scratch."""
    base = Path(base_dir) if base_dir is not None else default_base_dir()
    out = base / "scratch"
    out.mkdir(parents=True, exist_ok=True)
    return out


def now_stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")
