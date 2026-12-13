"""Background workers for bounded AI planning and registered action execution."""
from PySide6.QtCore import QThread, Signal
from threading import Event

from app.agent.actions import build_action_registry
from app.agent.executor import AgentExecutor, AgentRunResult
from app.agent.task_supervisor import TaskSupervisor
from app.brain import BrainRequest, ModelRole, NOVABrain
from app.brain.provider_adapter import TaskPlanningRouter
from app.agent.planner import parse_plan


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
            if self._cancelled.is_set():
                return
            router = TaskPlanningRouter()
            brain = NOVABrain(router)
            result = brain.respond(
                BrainRequest(
                    self.task,
                    conversation_id="desktop-task-planning",
                    channel="desktop-task",
                ),
                role=ModelRole.PLANNER,
            )
            if self._cancelled.is_set():
                return
            if result.status != "completed":
                raise RuntimeError(result.text or "NOVA could not prepare the desktop task plan.")
            plan = parse_plan(result.text)
            if not self._cancelled.is_set():
                self.planned.emit(router.last_provider, plan)
        except Exception as error:
            if not self._cancelled.is_set():
                self.failed.emit(str(error))


class AgentExecutionWorker(QThread):
    completed = Signal(object)
    progress = Signal(int, int, str)

    def __init__(self, plan, supervisor=None, parent=None, max_seconds=600.0):
        super().__init__(parent)
        self.plan = plan
        self.supervisor = supervisor or TaskSupervisor(max_seconds=max_seconds)

    def stop(self):
        self.supervisor.stop()

    def pause(self):
        self.supervisor.pause()

    def resume(self):
        self.supervisor.resume()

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
        self.supervisor.start_clock()
        result = executor.run(self.plan.steps)
        if getattr(self.supervisor, "expired", False) and result.status == "stopped":
            minutes = int(self.supervisor.max_seconds // 60) or 1
            result = AgentRunResult(
                "stopped", result.completed, result.failed_step,
                "Stopped after the %d minute limit. The step that was running did "
                "not finish, and nothing further was started." % minutes,
            )
        self.completed.emit(result)
