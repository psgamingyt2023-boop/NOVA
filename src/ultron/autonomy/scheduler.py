"""The timer. It fires, and the only thing it can do is hand over to the job.

AUTONOMY_FLOOR.md §12: autonomy cannot schedule new autonomous work. So a
schedule is created by him, through the tray or Settings, and creating one while
an unattended run is in progress is refused.

The important property is what the scheduler *cannot* do. It holds a ReadJob and
nothing else: no ActionLog, no ApprovalStore, no AutonomyActions. A fired timer
therefore has exactly one reachable effect, job.run(folder), and that job asks
RunWindow and goes through the gate for every file. A fire with the switch off
does nothing at all, even though the timer fired on time.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ultron.autonomy.jobs import ReadJob
from ultron.autonomy.log import ActionLogError, default_base_dir
from ultron.autonomy.settings import in_autonomous_run, now_stamp


@dataclass
class Schedule:
    """One recurring read of one folder."""

    folder: str
    every_minutes: int
    id: str = ""
    enabled: bool = True
    last_run: str = ""

    def due(self, now: float | None = None) -> bool:
        if not self.enabled:
            return False
        if not self.last_run:
            return True
        try:
            last = time.mktime(time.strptime(self.last_run, "%Y-%m-%dT%H:%M:%S%z"))
        except (ValueError, TypeError):
            return True
        return (now or time.time()) >= last + max(5, self.every_minutes) * 60


class Scheduler:
    """A list of schedules and a fire method. It can only call the job."""

    def __init__(self, job: ReadJob, base_dir: str | os.PathLike[str] | None = None) -> None:
        self.job = job
        self.base = Path(base_dir) if base_dir is not None else Path(job.actions.settings.base)
        self.path = self.base / "schedules.json"

    # ------------------------------------------------------------------ storing

    def load(self) -> list[Schedule]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        out: list[Schedule] = []
        for row in raw if isinstance(raw, list) else []:
            try:
                out.append(Schedule(**{k: row[k] for k in ("folder", "every_minutes", "id", "enabled", "last_run") if k in row}))
            except TypeError:
                continue
        return out

    def _save(self, schedules: list[Schedule]) -> None:
        self.path.write_text(json.dumps([asdict(s) for s in schedules], indent=2) + "\n", encoding="utf-8")

    def add(self, folder: str | os.PathLike[str], every_minutes: int) -> Schedule:
        """He adds a schedule. Autonomy may not add one for itself."""
        if in_autonomous_run():
            raise ActionLogError("refused: autonomy may not schedule its own work")
        if every_minutes < 5:
            raise ActionLogError("refused: a schedule runs every five minutes at the least")
        schedule = Schedule(folder=str(folder), every_minutes=int(every_minutes), id="sch-" + uuid.uuid4().hex[:12])
        schedules = self.load()
        schedules.append(schedule)
        self._save(schedules)
        return schedule

    def remove(self, schedule_id: str) -> bool:
        schedules = [s for s in self.load() if s.id != schedule_id]
        self._save(schedules)
        return True

    # ------------------------------------------------------------------ firing

    def fire(self, now: float | None = None) -> list[dict[str, Any]]:
        """Run every due schedule. The only call this can make is job.run."""
        results: list[dict[str, Any]] = []
        schedules = self.load()
        changed = False
        for schedule in schedules:
            if not schedule.due(now):
                continue
            result = self.job.run(schedule.folder)
            results.append(
                {
                    "schedule_id": schedule.id,
                    "folder": schedule.folder,
                    "ran": result.ran,
                    "reason": result.reason,
                    "summary_path": result.summary_path,
                }
            )
            schedule.last_run = now_stamp()
            changed = True
        if changed:
            self._save(schedules)
        return results
