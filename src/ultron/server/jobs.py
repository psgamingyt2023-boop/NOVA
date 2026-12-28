# NOVA: written for this fork by Poorav Solanki, 28 December 2026.
"""Long jobs: a plan, its steps in order, and the truth about where it stopped.

He asked for "long multitasking including multiple steps", which the sentence splitter
could not do: it ran a couple of commands in one breath and gave up as soon as a step
needed thinking. A job is the honest version.

What a job guarantees:
- the plan is written down before anything runs, and he can see it;
- steps run in order, one at a time, and each one's outcome is recorded;
- a failed step stops the job and says which one, with what it said, instead of
  carrying on and claiming the rest happened;
- the record is on disk, so a job outlives the window, and a job that was running when
  NOVA stopped is reported as interrupted rather than silently forgotten;
- progress is spoken through the same event channel as reminders.

Nothing here talks to a model: the caller passes a runner, so the brain decides how a
step is executed (fast path first, the model only for the steps that need it).
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

logger = logging.getLogger(__name__)

# runner(step_text, number, total) -> (ok, what_happened)
Runner = Callable[[str, int, int], "tuple[bool, str]"]

PENDING, RUNNING, DONE, FAILED, STOPPED, INTERRUPTED = (
    "pending",
    "running",
    "done",
    "failed",
    "stopped",
    "interrupted",
)


@dataclass
class Step:
    n: int
    text: str
    status: str = PENDING
    started: float = 0.0
    ended: float = 0.0
    result: str = ""


@dataclass
class Job:
    id: str
    title: str
    steps: list[Step] = field(default_factory=list)
    status: str = PENDING
    created: float = 0.0
    updated: float = 0.0
    conversation: str = ""
    note: str = ""
    current: int = 0  # 1-based number of the step running now, 0 when none

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["total"] = len(self.steps)
        d["done_count"] = sum(1 for s in self.steps if s.status == DONE)
        # NOVA: how long it took, so Settings can say "2 minutes" instead of a start time.
        d["took"] = round(max(0.0, (self.updated or 0.0) - (self.created or 0.0)), 1)
        return d

    def line(self) -> str:
        """One line for a person: what it is, where it is, and how it ended."""
        total = len(self.steps)
        if self.status == RUNNING:
            return f"{self.title}: step {self.current} of {total}"
        if self.status == DONE:
            took = max(0.0, (self.updated or 0.0) - (self.created or 0.0))
            how = (
                ""
                if took < 1
                else f" in {int(took)}s" if took < 90 else f" in {round(took / 60)} min"
            )
            return f"{self.title}: finished, {total} steps{how}"
        if self.status == FAILED:
            failed = next((s for s in self.steps if s.status == FAILED), None)
            which = f"step {failed.n} ({failed.text})" if failed else "a step"
            return f"{self.title}: stopped at {which}"
        if self.status == INTERRUPTED:
            done = sum(1 for s in self.steps if s.status == DONE)
            return f"{self.title}: interrupted with {total - done} steps left"
        if self.status == STOPPED:
            return f"{self.title}: stopped on request"
        return f"{self.title}: {total} steps, not started"


_LOCK = threading.RLock()
JOBS: dict[str, Job] = {}
_FILE = None  # set by configure()
_stop: set[str] = set()


def configure(path) -> None:
    """Point the store at .openjarvis/jobs.json and load what is already there."""
    global _FILE
    _FILE = path
    load()


KEEP = 50  # finished jobs kept on disk; unfinished ones are never dropped


def _trim() -> None:
    """Keep the record bounded. Called under the lock, before every save.

    NOVA: the file was written in full on every step of every job and nothing was ever
    removed, so after weeks of use the record grows without limit for no one's benefit.
    A job that is still running, failed or interrupted is always kept: that is the one he
    may want to carry on.
    """
    if len(JOBS) <= KEEP:
        return
    finished = sorted(
        (j for j in JOBS.values() if j.status == DONE), key=lambda j: j.updated
    )
    for job in finished[: max(0, len(JOBS) - KEEP)]:
        JOBS.pop(job.id, None)


def _persist() -> None:
    if _FILE is None:
        return
    try:
        _FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _FILE.with_suffix(".tmp")
        with _LOCK:
            _trim()
            payload = {"jobs": [j.as_dict() for j in JOBS.values()]}
        tmp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        tmp.replace(_FILE)
    except OSError:
        logger.warning("Could not save the job list", exc_info=True)


def load() -> None:
    """Read the job list back. A job that was running when NOVA stopped is interrupted."""
    if _FILE is None or not _FILE.is_file():
        return
    try:
        data = json.loads(_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    with _LOCK:
        JOBS.clear()
        for raw in data.get("jobs") or []:
            try:
                steps = [Step(**s) for s in raw.get("steps") or []]
                job = Job(
                    id=str(raw["id"]),
                    title=str(raw.get("title") or "job"),
                    steps=steps,
                    status=str(raw.get("status") or PENDING),
                    created=float(raw.get("created") or 0.0),
                    updated=float(raw.get("updated") or 0.0),
                    conversation=str(raw.get("conversation") or ""),
                    note=str(raw.get("note") or ""),
                    current=int(raw.get("current") or 0),
                )
            except (KeyError, TypeError, ValueError):
                continue
            if job.status == RUNNING:
                job.status = INTERRUPTED
                for step in job.steps:
                    if step.status == RUNNING:
                        step.status = INTERRUPTED
            JOBS[job.id] = job


def create(title: str, steps: list[str], conversation: str = "") -> Job:
    """Write the plan down. Nothing runs until start()."""
    clean = [s.strip() for s in steps if s and s.strip()]
    job = Job(
        id=uuid.uuid4().hex[:10],
        title=(title or "job").strip()[:80],
        steps=[Step(n=i, text=t) for i, t in enumerate(clean, 1)],
        created=time.time(),
        updated=time.time(),
        conversation=conversation,
    )
    with _LOCK:
        JOBS[job.id] = job
    _persist()
    return job


def get(job_id: str) -> Job | None:
    with _LOCK:
        return JOBS.get(job_id)


def listing(limit: int = 20) -> list[dict[str, Any]]:
    with _LOCK:
        jobs = sorted(JOBS.values(), key=lambda j: j.created, reverse=True)[:limit]
        return [j.as_dict() for j in jobs]


def active() -> Job | None:
    with _LOCK:
        for job in JOBS.values():
            if job.status == RUNNING:
                return job
    return None


def unfinished() -> list[Job]:
    """Jobs that are half done: what a welcome-back greeting should mention."""
    with _LOCK:
        return [
            j
            for j in JOBS.values()
            if j.status in (RUNNING, INTERRUPTED, FAILED, STOPPED)
        ]


def finished_since(when: float) -> list[Job]:
    with _LOCK:
        return [j for j in JOBS.values() if j.status == DONE and j.updated >= when]


def stop(job_id: str) -> bool:
    with _LOCK:
        job = JOBS.get(job_id)
        if job is None:
            return False
        _stop.add(job_id)
        if job.status == RUNNING:
            job.note = "stopped on request"
    return True


def resume(job_id: str, runner: Runner, *, speak: bool = True) -> Job | None:
    """Carry on from the step that failed.

    NOVA: a long job that stopped at step 4 of 9 used to be a dead record. Now the
    steps that worked stay done, the failed one and everything after it go back to
    pending, and the job runs again from there.
    """
    with _LOCK:
        job = JOBS.get(job_id)
        if job is None:
            return None
        _stop.discard(job_id)
        for step in job.steps:
            if step.status in (FAILED, INTERRUPTED, STOPPED):
                step.status = PENDING
                step.result = ""
                step.started = 0.0
                step.ended = 0.0
        job.status = PENDING
        job.note = ""
        job.updated = time.time()
    _persist()
    start(job, runner, speak=speak)
    return job


def _say(text: str, kind: str = "job") -> None:
    """Speak progress through the same channel as reminders, if it is available."""
    try:
        from ultron.server import assistant_tools

        assistant_tools.push_event(kind, text)
    except Exception:  # noqa: BLE001 - a missing event channel must not stop a job
        logger.debug("No event channel for job progress", exc_info=True)


def start(job: Job, runner: Runner, *, speak: bool = True) -> threading.Thread:
    """Run the steps in order on a background thread and keep the record true."""

    def work() -> None:
        job.status = RUNNING
        job.updated = time.time()
        _persist()
        if speak:
            _say(f"Starting {job.title}: {len(job.steps)} steps.")
        for step in job.steps:
            if step.status == DONE:
                continue  # a resumed job picks up where it stopped, it does not repeat
            if job.id in _stop:
                job.status = STOPPED
                step.status = STOPPED if step.status == PENDING else step.status
                break
            step.status = RUNNING
            step.started = time.time()
            job.current = step.n
            job.updated = time.time()
            _persist()
            try:
                ok, result = runner(step.text, step.n, len(job.steps))
            except Exception as exc:  # noqa: BLE001 - a step that throws is a failed step
                logger.exception("Job step %d failed", step.n)
                ok, result = False, f"{type(exc).__name__}: {exc}"
            step.ended = time.time()
            step.result = (result or "")[:600]
            step.status = DONE if ok else FAILED
            job.updated = time.time()
            _persist()
            if speak:
                if ok:
                    _say(f"Step {step.n} of {len(job.steps)} done: {step.text}.")
                else:
                    _say(
                        f"Step {step.n} of {len(job.steps)} failed: {step.text}. "
                        f"{step.result[:200]}"
                    )
            if not ok:
                job.status = FAILED
                job.note = f"step {step.n}: {step.result[:300]}"
                job.updated = time.time()
                _persist()
                if speak:
                    _say(f"{job.title} stopped at step {step.n}.")
                return
        else:
            job.status = DONE
        job.current = 0
        job.updated = time.time()
        _persist()
        if speak and job.status == DONE:
            # NOVA: one completion message, and it says how long the job took - "all 3 steps"
            # alone left him asking whether that had just happened or an hour ago.
            took = max(0.0, job.updated - (job.created or job.updated))
            how = (
                "in under a second"
                if took < 1
                else f"in {int(took)} second{'s' if int(took) != 1 else ''}"
            )
            _say(f"{job.title} is finished, all {len(job.steps)} steps, {how}.")

    thread = threading.Thread(target=work, daemon=True, name=f"nova-job-{job.id}")
    thread.start()
    return thread
