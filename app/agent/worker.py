"""Background workers for bounded AI planning and registered action execution."""
from PySide6.QtCore import QThread, Signal
from threading import Event

from app.agent.actions import build_action_registry
from app.agent.executor import AgentExecutor
from app.agent.planner import build_planner_prompt, parse_plan
from app.agent.task_supervisor import TaskSupervisor
from app.intelligence.providers import ask_ai


class AgentPlanningWorker(QThread):
    planned = Signal(str, object)
    failed = Signal(str)

    def __init__(self, task, parent=None):
        super().__init__(parent)
        self.task = str(task)
        self._cancelled = Event()

    def cancel(self):
        self._cancelled.set()

    def run(self):
        try:
            prompt = build_planner_prompt(self.task)
            if self._cancelled.is_set():
                return
            provider, response = ask_ai(prompt, history=[])
            if self._cancelled.is_set():
                return
            plan = parse_plan(response)
            if not self._cancelled.is_set():
                self.planned.emit(provider, plan)
        except Exception as error:
            if not self._cancelled.is_set():
                self.failed.emit(str(error))


class AgentExecutionWorker(QThread):
    completed = Signal(object)
    progress = Signal(int, int, str)

    def __init__(self, plan, supervisor=None, parent=None):
        super().__init__(parent)
        self.plan = plan
        self.supervisor = supervisor or TaskSupervisor()

    def stop(self):
        self.supervisor.stop()

    def run(self):
        executor = AgentExecutor(
            actions=build_action_registry(),
            supervisor=self.supervisor,
            # The UI obtains one explicit approval for the complete reviewed plan.
            approve=lambda step: True,
            progress=lambda index, total, step: self.progress.emit(
                index, total, step.description
            ),
            max_steps=12,
        )
        result = executor.run(self.plan.steps)
        self.completed.emit(result)
