"""Stop, and the state he can see while a run is going.

AUTONOMY_FLOOR.md §10: a stop button that halts immediately, and an automatic
stop when he starts typing. "Immediately" here means between files, not after the
whole folder: a run checks the stop signal before every file it opens, so the
longest he waits is one file.

The signal lives in this process, which is where the run lives. The tray, the
Settings screen and the timer all reach it through the same object, so there is
one answer to "is it stopping".
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class RunState:
    """What is happening right now, for the screen that has to show it."""

    running: bool = False
    started_at: float = 0.0
    folder: str = ""
    files_read: int = 0
    stopped_by: str = ""
    last_result: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "folder": self.folder,
            "files_read": self.files_read,
            "started_at": self.started_at,
            "stopped_by": self.stopped_by,
            "last_result": self.last_result,
        }


class StopControl:
    """The stop button, and the reason a run stopped."""

    def __init__(self) -> None:
        self._event = threading.Event()
        # Re-entrant: begin() clears the previous stop while holding the lock, and a
        # plain Lock deadlocked the first time it was run.
        self._lock = threading.RLock()
        self._reason = ""
        self.state = RunState()

    # ------------------------------------------------------------------ asking

    def should_stop(self) -> bool:
        return self._event.is_set()

    @property
    def reason(self) -> str:
        with self._lock:
            return self._reason

    # ----------------------------------------------------------------- signals

    def press(self, reason: str = "you pressed stop") -> None:
        with self._lock:
            self._reason = reason
        self._event.set()

    def clear(self) -> None:
        with self._lock:
            self._reason = ""
        self._event.clear()

    # ------------------------------------------------------------------ state

    def begin(self, folder: str) -> None:
        with self._lock:
            self.clear()
            self.state = RunState(running=True, started_at=time.time(), folder=str(folder))

    def note_file(self) -> None:
        with self._lock:
            self.state.files_read += 1

    def end(self, result: dict[str, Any], stopped_by: str = "") -> None:
        with self._lock:
            self.state.running = False
            self.state.stopped_by = stopped_by
            self.state.last_result = result


#: One control per process: the tray, the routes and the job all use this.
CONTROL = StopControl()
