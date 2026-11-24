"""Validation for generated cloud project bundles.

This module validates text-file manifests before a future isolated worker can
materialize them. It never writes files, installs packages or executes code.
"""
import json
import re
from pathlib import PurePosixPath
from typing import Any

MAX_FILES = 200
MAX_FILE_BYTES = 512_000
MAX_TOTAL_BYTES = 8_000_000
MAX_PATH_LENGTH = 240
PROJECT_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
BLOCKED_PARTS = {
    ".git", ".ssh", ".aws", ".azure", ".config", "node_modules",
    ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
}
BLOCKED_NAMES = {
    ".env", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa",
    "credentials", "credentials.json", "secrets.json", "token.json",
    ".npmrc", ".pypirc", ".netrc", "authorized_keys", "known_hosts",
    ".dockerconfigjson",
}
BLOCKED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".crt"}


class WorkspaceValidationError(ValueError):
    """Raised when a generated project bundle is unsafe or malformed."""


def _validate_relative_path(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_PATH_LENGTH:
        raise WorkspaceValidationError("Each project file needs a short relative path.")
    if "\x00" in value or "\\" in value or value.startswith("/") or re.match(r"^[A-Za-z]:", value):
        raise WorkspaceValidationError("Project paths must use safe relative POSIX paths.")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in value.split("/")):
        raise WorkspaceValidationError("Project paths cannot be absolute or traverse directories.")
    parts = [part.lower() for part in path.parts]
    if any(part in BLOCKED_PARTS for part in parts):
        raise WorkspaceValidationError("Project bundle contains a blocked system or dependency directory.")
    filename = parts[-1]
    if filename in BLOCKED_NAMES or filename.startswith(".env") or PurePosixPath(filename).suffix in BLOCKED_SUFFIXES:
        raise WorkspaceValidationError("Project bundle cannot include secret or private-key files.")
    if filename in {".ds_store", "thumbs.db"}:
        raise WorkspaceValidationError("Project bundle contains an operating-system metadata file.")
    return path.as_posix()


def validate_project_bundle(raw: str | dict) -> dict:
    """Validate a bounded text-only project bundle and return a normalized copy."""
    try:
        payload = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, json.JSONDecodeError) as error:
        raise WorkspaceValidationError("Project bundle is not valid JSON.") from error

    if not isinstance(payload, dict) or set(payload) != {"project_name", "files"}:
        raise WorkspaceValidationError("Project bundle must contain only project_name and files.")
    name = payload["project_name"]
    files = payload["files"]
    if not isinstance(name, str) or not PROJECT_NAME_RE.fullmatch(name):
        raise WorkspaceValidationError("Project name must be a simple 1–64 character identifier.")
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise WorkspaceValidationError(f"Project bundle must contain between 1 and {MAX_FILES} files.")

    normalized = []
    seen = set()
    total_bytes = 0
    for index, item in enumerate(files, start=1):
        if not isinstance(item, dict) or set(item) != {"path", "content"}:
            raise WorkspaceValidationError(f"Project file {index} must contain only path and content.")
        path = _validate_relative_path(item["path"])
        key = path.casefold()
        if key in seen:
            raise WorkspaceValidationError("Project bundle contains duplicate or case-colliding paths.")
        seen.add(key)
        content = item["content"]
        if not isinstance(content, str):
            raise WorkspaceValidationError(f"Project file {index} must contain UTF-8 text.")
        if "\x00" in content:
            raise WorkspaceValidationError(f"Project file {index} contains binary null bytes.")
        encoded = content.encode("utf-8")
        if len(encoded) > MAX_FILE_BYTES:
            raise WorkspaceValidationError(f"Project file {index} exceeds the per-file size limit.")
        total_bytes += len(encoded)
        if total_bytes > MAX_TOTAL_BYTES:
            raise WorkspaceValidationError("Project bundle exceeds the total size limit.")
        normalized.append({"path": path, "content": content})

    return {
        "project_name": name,
        "files": normalized,
        "file_count": len(normalized),
        "total_bytes": total_bytes,
        "execution_enabled": False,
        "notice": "Validated manifest only. No files were written and no code was executed.",
    }
