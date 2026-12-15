"""Secure local credential access for NOVA.

Three rules, in order of importance:

1. A key is never written in plain text anywhere. On Windows the credential
   lives in the Windows Credential Manager, which is DPAPI-encrypted and tied to
   this Windows account. If that vault is unavailable, NOVA encrypts the value
   itself with DPAPI (CryptProtectData, user scope, per-entry entropy) into
   `%LOCALAPPDATA%\\NOVA\\credentials\\<name>.bin`. If neither is available it
   refuses to store the key rather than falling back to a text file.
2. A key is never logged, audited, exported or shown. Values are registered with
   `app.core.secret_guard`, which scrubs them from log lines, the audit log, the
   transcript and the diagnostics report. The UI may show the last four
   characters through `describe()` and nothing more.
3. A key that cannot be decrypted on this machine or this Windows account is
   reported as exactly that, and NOVA falls back to its own local brain instead
   of failing.
"""
from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import os
import sys
import tempfile
from pathlib import Path
from typing import Optional

from app.core import secret_guard

SERVICE_NAME = "NOVA"

# Why the last read failed, per credential name, in words the UI can show.
LAST_ERROR: dict[str, str] = {}

_UNREADABLE = ("The saved key cannot be read on this PC or this Windows account. "
               "It was stored with this account's own encryption, so a different "
               "account, a copied profile or a restored backup cannot open it.")
_ENTROPY = b"NOVA.credentials.v1"


def _base_dir() -> Path:
    """A writable root that never raises, even with the environment stripped.

    Path.home() raises on Windows when no profile variable is set, and a missing
    home directory must not turn "no key configured" into a crash.
    """
    for name in ("LOCALAPPDATA", "APPDATA", "HOME", "USERPROFILE"):
        value = os.getenv(name, "").strip()
        if value:
            return Path(value)
    try:
        return Path.home()
    except Exception:                                          # noqa: BLE001
        return Path(tempfile.gettempdir())


def credentials_dir() -> Path:
    base = os.getenv("NOVA_CREDENTIALS_DIR", "").strip()
    if base:
        return Path(base)
    if sys.platform == "win32":
        return _base_dir() / "NOVA" / "credentials"
    return _base_dir() / ".local" / "share" / "NOVA" / "credentials"


def _dpapi_available() -> bool:
    return sys.platform == "win32"


def _dpapi_crypt(data: bytes, unprotect: bool) -> bytes:
    """CryptProtectData / CryptUnprotectData, user-scoped, with per-entry entropy."""
    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(payload: bytes) -> _Blob:
        buffer = ctypes.create_string_buffer(payload, len(payload))
        return _Blob(len(payload), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))

    source = blob(data)
    entropy = blob(_ENTROPY)
    result = _Blob()
    function = (ctypes.windll.crypt32.CryptUnprotectData if unprotect
                else ctypes.windll.crypt32.CryptProtectData)
    if unprotect:
        ok = function(ctypes.byref(source), None, ctypes.byref(entropy), None, None,
                      0, ctypes.byref(result))
    else:
        ok = function(ctypes.byref(source), "NOVA", ctypes.byref(entropy), None, None,
                      0, ctypes.byref(result))
    if not ok:
        raise OSError("DPAPI refused the operation")
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(result.pbData)


def _file_path(name: str) -> Path:
    safe = "".join(character if character.isalnum() or character in "-_" else "_"
                   for character in name)
    return credentials_dir() / (safe + ".bin")


def _keyring():
    try:
        import keyring

        return keyring
    except Exception:                                          # noqa: BLE001
        return None


def _store_with_keyring(name: str, value: str) -> bool:
    keyring = _keyring()
    if keyring is None:
        return False
    try:
        keyring.set_password(SERVICE_NAME, name, value)
        return True
    except Exception:                                          # noqa: BLE001
        return False


def _read_with_keyring(name: str) -> Optional[str]:
    keyring = _keyring()
    if keyring is None:
        # No vault at all: nothing was ever stored here, which is "not set",
        # not "saved but unreadable".
        return None
    try:
        value = keyring.get_password(SERVICE_NAME, name)
    except Exception as error:                                 # noqa: BLE001
        if "not found" not in str(error).casefold() and _file_path(name).exists():
            LAST_ERROR[name] = _unreadable_reason(error)
        return None
    return value.strip() if isinstance(value, str) and value.strip() else None


def _delete_with_keyring(name: str) -> bool:
    keyring = _keyring()
    if keyring is None:
        return False
    try:
        keyring.delete_password(SERVICE_NAME, name)
        return True
    except Exception as error:                                 # noqa: BLE001
        return "not found" in str(error).casefold()


def _unreadable_reason(error: Exception) -> str:
    text = str(error).casefold()
    if "not found" in text:
        return ""
    return _UNREADABLE


def _store_with_dpapi(name: str, value: str) -> bool:
    if not _dpapi_available():
        return False
    try:
        sealed = _dpapi_crypt(value.encode("utf-8"), unprotect=False)
        path = _file_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64encode(sealed))
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return True
    except Exception:                                          # noqa: BLE001
        return False


def _read_with_dpapi(name: str) -> Optional[str]:
    if not _dpapi_available():
        return None
    try:
        path = _file_path(name)
    except Exception:                                          # noqa: BLE001
        LAST_ERROR[name] = _UNREADABLE
        return None
    try:
        if not path.is_file():
            return None
        sealed = base64.b64decode(path.read_bytes())
        return _dpapi_crypt(sealed, unprotect=True).decode("utf-8").strip() or None
    except Exception:                                          # noqa: BLE001
        LAST_ERROR[name] = _UNREADABLE
        return None


def _delete_with_dpapi(name: str) -> bool:
    path = _file_path(name)
    try:
        path.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def get_secret(name: str) -> Optional[str]:
    """Read a development environment value or the OS-protected credential."""
    env_value = os.getenv(name, "").strip()
    if env_value:
        secret_guard.remember(env_value)
        return env_value
    value = _read_with_keyring(name)
    if value:
        secret_guard.remember(value)
        LAST_ERROR.pop(name, None)
        return value
    value = _read_with_dpapi(name)
    if value:
        secret_guard.remember(value)
        LAST_ERROR.pop(name, None)
        return value
    try:
        stored_blob = _file_path(name).exists()
    except Exception:                                          # noqa: BLE001
        stored_blob = False
    if not stored_blob:
        LAST_ERROR.pop(name, None)
    return None


def set_secret(name: str, value: str) -> None:
    """Store a credential, encrypted at rest, or refuse to store it at all."""
    if not name or not isinstance(value, str) or not value.strip():
        raise ValueError("A credential name and non-empty value are required.")
    cleaned = value.strip()
    secret_guard.remember(cleaned)
    LAST_ERROR.pop(name, None)
    if _store_with_keyring(name, cleaned):
        # A stale DPAPI copy must not shadow or duplicate the live one.
        _delete_with_dpapi(name)
        return
    if _store_with_dpapi(name, cleaned):
        return
    secret_guard.forget(cleaned)
    raise RuntimeError(
        "NOVA could not store this key safely on this machine. Windows encryption "
        "(DPAPI) and the Windows credential vault are both unavailable, and NOVA will "
        "not write a key to a plain file. The key was not saved."
    )


def delete_secret(name: str) -> None:
    """Remove a credential from every place it could be stored."""
    _delete_with_keyring(name)
    _delete_with_dpapi(name)
    LAST_ERROR.pop(name, None)


def has_secret(name: str) -> bool:
    return bool(get_secret(name))


def describe(name: str) -> str:
    """One line for the UI: whether it is saved, and never the key itself."""
    value = get_secret(name)
    if value:
        return "saved · " + secret_guard.mask(value) + " · encrypted for this Windows account"
    reason = LAST_ERROR.get(name)
    if reason:
        return "saved but unreadable here · using NOVA's own brain"
    return "not set"


def read_error(name: str) -> str:
    """The plain explanation of a failed read, or an empty string."""
    return LAST_ERROR.get(name, "")


def storage_kind() -> str:
    """Where a key would go right now, in words the UI can show honestly."""
    if _keyring() is not None:
        return "the Windows Credential Manager, encrypted with DPAPI"
    if _dpapi_available():
        return "a DPAPI-encrypted file in your profile"
    return "nowhere: this system has no safe store, so a key is not saved"
