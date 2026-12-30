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

    def folder_status(self) -> list[dict[str, Any]]:
        """Every folder he named, with its real path and whether it is on this PC.

        A missing folder is never dropped: dropping it would quietly narrow the
        scope and make the list disagree with what he chose. It stays, marked, so
        he can see that it is not in scope on this machine.
        """
        out: list[dict[str, Any]] = []
        for name, path in zip(self.load()["folders"], self.folders()):
            out.append({"name": str(name), "path": str(path), "exists": path.is_dir()})
        return out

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

# AUTONOMY_FLOOR.md §3: these stay unreadable even inside a folder he named.
#
# The lists are deliberately generous. Refusing a harmless file costs him a
# message; reading a secret costs him everything, so the rule is written to
# over-refuse and to say plainly why.

#: Any path with one of these as a directory, at any depth.
CREDENTIAL_DIRS = {
    # keys and developer credentials
    ".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker", ".password-store",
    ".config", "gcloud", ".terraform.d", ".azure-cli",
    # password managers and wallets
    "1password", "bitwarden", "keepass", "lastpass", "dashlane", "nordpass",
    "keychains", "keychain", "wallets", "metamask", "exodus", "electrum",
    "atomic", "coinomi", "trust wallet",
    # browser profile stores
    "user data", "profiles", "login data", "cookies", "local storage",
    # a browser's own folders
    "google", "chrome", "chromium", "edge", "firefox", "mozilla",
    "brave-browser", "brave software", "opera software", "opera", "vivaldi", "safari",
}

#: A file with one of these names, lowercased.
CREDENTIAL_NAMES = {
    # environment and package-manager secrets
    ".env", ".npmrc", ".netrc", ".pgpass", ".htpasswd", ".git-credentials",
    ".my.cnf", ".boto", "pip.conf",
    # keys
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "known_hosts", "authorized_keys",
    "credentials", "credentials.json", "credentials.db", "application_default_credentials.json",
    "access_tokens.db", "secrets.json", "secret.json", "auth.json", "token.json",
    "session.json", "hosts.yml", "config.json",
    # browser stores
    "login data", "cookies", "cookies-journal", "local state", "web data",
    "key4.db", "key3.db", "cert9.db", "logins.json", "signons.sqlite",
    # password managers and wallets
    "passwords.kdbx", "wallet.dat", "wallet", "keystore", "keystore.json",
    "seeds.txt", "seed.txt", "seed", "mnemonic.txt",
}

#: A file ending like one of these.
CREDENTIAL_SUFFIXES = {
    ".pem", ".key", ".pfx", ".p12", ".keystore", ".jks", ".kdbx", ".kdb",
    ".wallet", ".ovpn", ".ppk", ".asc", ".gpg", ".pgp", ".env",
}


def _looks_like_env(name: str) -> bool:
    return name == ".env" or name.startswith(".env.") or name.endswith(".env")


def is_credential_path(path: str | os.PathLike[str]) -> bool:
    """Would reading this leak a secret? AUTONOMY_FLOOR.md §3, in code.

    The path is resolved first, so a symlink or a junction inside a named folder
    cannot point at ``.ssh`` and be judged by the name it was called. Every
    directory component is checked, not only the filename, so a file two levels
    down inside a browser profile is refused as well. Matching is lowercased, so
    ``.SSH/ID_RSA`` is the same file as ``.ssh/id_rsa``.
    """
    try:
        resolved = Path(str(path)).expanduser().resolve()
    except OSError:  # pragma: no cover - unreadable parent
        resolved = Path(str(path))
    parts = [part.lower() for part in resolved.parts]
    if not parts:
        return False
    name = parts[-1]
    if name in CREDENTIAL_NAMES or _looks_like_env(name):
        return True
    if any(name.endswith(suffix) for suffix in CREDENTIAL_SUFFIXES):
        return True
    # Any directory on the way down, and the folder itself: a folder called .ssh
    # is refused as a thing to list, not only as a place files hide in.
    if any(part in CREDENTIAL_DIRS for part in parts):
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
