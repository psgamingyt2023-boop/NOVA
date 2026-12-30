"""What this PC's NOVA actually is, in one place.

The point is one screenshot: which build answered, on which port, from which
folder, and the last line of the backend's own error log. Every field here is
something the backend knows about itself, so it is reported rather than guessed.

It reads only NOVA's own log files, by fixed name, never a path the caller chose.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request

#: When this process started importing NOVA's server. Uptime is measured from here,
#: a second or two before the port opens: close enough for "how long has this been
#: up", and it needs nothing outside the standard library.
_STARTED_AT = time.time()

#: The files NOVA writes when something goes wrong, in the order they matter.
_LOG_NAMES = ("server-crash.log", "desktop-services.log", "desktop.log", "update.log")

#: What counts as an error line when scanning a log's tail.
_ERROR_MARKERS = ("traceback", "error", "exception", "critical", "failed", "refused")

#: How much of a log's end to read. A crash is at the end, not the start.
_TAIL_BYTES = 64 * 1024

#: A log line longer than this is cut: the panel shows one line, not a dump.
_LINE_LIMIT = 400


def _log_dir() -> Path:
    """NOVA's own folder: the one the logs and the settings live in."""
    from ultron.core.paths import get_config_dir

    return get_config_dir()


def _last_error(directory: Path) -> dict[str, Any] | None:
    """The newest error line across NOVA's own logs, or None when there is none.

    Newest *file* wins, and inside it the last matching line: the fault someone is
    looking for is the most recent one, not the first one ever written.
    """
    best: dict[str, Any] | None = None
    for name in _LOG_NAMES:
        path = directory / name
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


def _version() -> str:
    try:
        from ultron.self_update import current_version

        return current_version()
    except Exception:  # noqa: BLE001 - a version it cannot read is "unknown", not a crash
        return "unknown"


def create_environment_router() -> APIRouter:
    """Build the router. Thin: every fact comes from this process or its own logs."""
    router = APIRouter(tags=["environment"])

    @router.get("/v1/environment")
    def environment(request: Request) -> dict[str, Any]:
        """Everything the "This PC" panel shows, answered by the backend itself."""
        # The port this request actually arrived on: the one the server bound, which
        # is not always 8000 (the app walks to a free port when another app holds it).
        server = request.scope.get("server") or ("", 0)
        try:
            port = int(server[1] or 0)
        except (TypeError, ValueError):
            port = 0

        directory = _log_dir()
        try:
            desktop = (directory / "desktop-version").read_text(encoding="utf-8").strip()
        except OSError:
            desktop = ""

        files: list[dict[str, Any]] = []
        for name in _LOG_NAMES:
            path = directory / name
            try:
                stat = path.stat()
            except OSError:
                continue
            files.append(
                {
                    "name": name,
                    "path": str(path),
                    "bytes": stat.st_size,
                    "modified": stat.st_mtime,
                }
            )

        state = getattr(request.app, "state", None)
        return {
            "answering": True,
            "product": "NOVA",
            "version": _version(),
            "desktop": desktop,
            "port": port,
            "pid": os.getpid(),
            "started_at": _STARTED_AT,
            "uptime_s": round(time.time() - _STARTED_AT),
            "log_dir": str(directory),
            "log_files": files,
            "last_error": _last_error(directory),
            "model": str(getattr(state, "model", "") or ""),
            "engine": str(getattr(state, "engine_name", "") or ""),
        }

    return router
