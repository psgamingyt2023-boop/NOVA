"""Write the plan off the UI thread.

Planning is one model call: a second on the 7B, a few on a cloud key. It happens
in a worker so the window keeps drawing, and the plan comes back as an object the
window can show before a single step runs.
"""
from PySide6.QtCore import QThread, Signal


class TaskPlanWorker(QThread):
    planned = Signal(object)          # a task_runner.Plan
    failed = Signal(str)

    def __init__(self, goal, ask, registry, source="typed", parent=None):
        super().__init__(parent)
        self.goal = str(goal or "")
        self.ask = ask
        self.registry = registry
        self.source = source

    def run(self):
        from app.core.task_runner import Planner

        try:
            planner = Planner(self.registry, ask=self.ask)
            plan = planner.plan(self.goal, source=self.source)
            self.planned.emit(plan)
        except Exception as error:                             # noqa: BLE001
            self.failed.emit("%s: %s" % (type(error).__name__, error))
