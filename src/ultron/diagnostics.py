"""What NOVA knows about this PC: its own logs, and the last thing that went wrong.

One place, because two things show it. The backend's /v1/environment feeds the
Settings panel while the backend is answering, and the tray writes the same facts
into a plain page for the case where it never comes up and there is no Settings
page to open at all.

It reads only NOVA's own files, by fixed name, never a path a caller chose.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

#: The files NOVA writes when something goes wrong, in the order they matter.
LOG_NAMES = ("server-crash.log", "desktop-services.log", "desktop.log", "update.log")

#: What counts as an error line when scanning a log's tail.
_ERROR_MARKERS = ("traceback", "error", "exception", "critical", "failed", "refused")

#: How much of a log's end to read. A crash is at the end, not the start.
_TAIL_BYTES = 64 * 1024

#: A log line longer than this is cut: the panel shows one line, not a dump.
_LINE_LIMIT = 400


def log_dir() -> Path:
    """NOVA's own folder: the one the logs and the settings live in."""
    from ultron.core.paths import get_config_dir

    return get_config_dir()


def log_files(directory: Path | None = None) -> list[dict[str, Any]]:
    """The logs that exist right now, with their size and write time."""
    base = directory or log_dir()
    found: list[dict[str, Any]] = []
    for name in LOG_NAMES:
        path = base / name
        try:
            stat = path.stat()
        except OSError:
            continue
        found.append(
            {"name": name, "path": str(path), "bytes": stat.st_size, "modified": stat.st_mtime}
        )
    return found


def last_error(directory: Path | None = None) -> dict[str, Any] | None:
    """The newest error line across NOVA's own logs, or None when there is none.

    Newest *file* wins, and inside it the last matching line: the fault someone is
    looking for is the most recent one, not the first one ever written.
    """
    base = directory or log_dir()
    best: dict[str, Any] | None = None
    for name in LOG_NAMES:
        path = base / name
        try:
            stat = path.stat()
        except OSError:
            continue
        if best is not None and stat.st_mtime <= float(best["at"]):
            continue
        try:
            with path.open("rb") as handle:
                if stat.st_size > _TAIL_BYTES:
                    handle.seek(-_TAIL_BYTES, os.SEEK_END)
                text = handle.read().decode("utf-8", "replace")
        except OSError:
            continue
        for line in reversed(text.splitlines()):
            low = line.lower()
            if any(marker in low for marker in _ERROR_MARKERS):
                best = {"file": name, "line": line.strip()[:_LINE_LIMIT], "at": stat.st_mtime}
                break
    return best


def version() -> str:
    """Which build this is, from the BUILD.txt the build writes beside the app."""
    try:
        from ultron.self_update import current_version

        return current_version()
    except Exception:  # noqa: BLE001 - a version it cannot read is "unknown", not a crash
        return "unknown"


def snapshot(port: int = 0, directory: Path | None = None) -> dict[str, Any]:
    """Everything both readers show, minus what only one of them can know.

    ``port`` is the port that was *asked*, so the page still names it when nothing
    is answering on it.
    """
    base = directory or log_dir()
    try:
        desktop = (base / "desktop-version").read_text(encoding="utf-8").strip()
    except OSError:
        desktop = ""
    return {
        "product": "NOVA",
        "version": version(),
        "desktop": desktop,
        "port": int(port or 0),
        "pid": os.getpid(),
        "log_dir": str(base),
        "log_files": log_files(base),
        "last_error": last_error(base),
        "checked_at": time.time(),
    }
