"""One step of a run, done off the window's thread.

The reason this exists: he asked for work it does while he is somewhere else, and a
window that freezes for the length of a step breaks exactly that. A step that copies a
large folder or waits on the network used to run on the window's own thread, so the
window stopped repainting until it finished.

The fallback is the feature, not insurance. If this worker cannot be created, does not
start, or faults for any reason, the window runs the same step on its own thread exactly
as it did before. A run never gets stuck because the threaded path was unavailable, and
nothing here is allowed to decide whether a step runs - it only decides where.

Nothing that opens a dialog or speaks happens on the worker thread: the runner's events
and its spoken lines come back as Qt signals, which are delivered on the window thread
because that is where they are connected.
"""
from __future__ import annotations

import weakref

from PySide6.QtCore import QThread, Signal

from app.core.task_runner import PlanStore, Runner
from app.core.undo import UndoStore


# Every worker that is alive, so a shutdown can wait for them instead of tearing a
# running thread out from under the database it is writing to.
_LIVE = weakref.WeakSet()


def wait_for_all(timeout_ms: int = 10_000) -> list:
    """Wait for every live step worker. Returns the ones that would not stop."""
    stuck = []
    for worker in list(_LIVE):
        try:
            if worker.isRunning() and not worker.wait(timeout_ms):
                stuck.append(worker)
        except RuntimeError:
            continue
    return stuck


class TaskStepWorker(QThread):
    """Runs exactly one step of one plan, then returns."""

    stepped = Signal(object)      # the plan after the step
    spoke = Signal(str)           # a line to say, on the window thread
    event_raised = Signal(object)  # a runner event, for the window thread to handle
    faulted = Signal(str)         # this thread could not do it; fall back

    def __init__(self, plan_store_path, undo_store_path, registry, plan_id,
                 audit=None, parent=None):
        super().__init__(parent)
        self.plan_store_path = plan_store_path
        self.undo_store_path = undo_store_path
        self.registry = registry
        self.plan_id = plan_id
        self.audit = audit
        _LIVE.add(self)

    def run(self):
        try:
            # Its own stores: a sqlite connection belongs to the thread that made it,
            # and the window's connections stay where they are.
            store = PlanStore(self.plan_store_path)
            undo_store = UndoStore(self.undo_store_path) if self.undo_store_path else None
            runner = Runner(store, self.registry, audit=self.audit,
                            on_event=self.event_raised.emit, speak=self.spoke.emit,
                            undo_store=undo_store)
            plan = runner.run_next(self.plan_id)
        except Exception as error:                             # noqa: BLE001
            # Anything at all: the window will do this step itself instead.
            self.faulted.emit("%s: %s" % (type(error).__name__, error))
            return
        self.stepped.emit(plan)
