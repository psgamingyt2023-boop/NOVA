"""What this PC's NOVA actually is, in one place.

The point is one screenshot: which build answered, on which port, from which
folder, and the last line of the backend's own error log. The reading lives in
ultron.diagnostics, because the tray shows the same facts when nothing answers.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Request

from ultron import diagnostics

#: When this process started importing NOVA's server. Uptime is measured from here,
#: a second or two before the port opens: close enough for "how long has this been
#: up", and it needs nothing outside the standard library.
_STARTED_AT = time.time()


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

        state = getattr(request.app, "state", None)
        return {
            "answering": True,
            **diagnostics.snapshot(port),
            "started_at": _STARTED_AT,
            "uptime_s": round(time.time() - _STARTED_AT),
            "model": str(getattr(state, "model", "") or ""),
            "engine": str(getattr(state, "engine_name", "") or ""),
        }

    return router
