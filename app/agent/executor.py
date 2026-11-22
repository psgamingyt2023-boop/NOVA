"""Bounded, interruptible executor for NOVA's future agent plans.

The executor accepts structured steps, never shell strings. Only application-
registered action handlers can run. Risky steps require an explicit approval
callback, and every step passes through the user-idle and stop gates.
"""
from dataclasses import dataclass, field
from itertools import islice
from typing import Any, Callable, Mapping

from app.agent.task_supervisor import TaskSupervisor


@dataclass(frozen=True)
class AgentStep:
    action: str
    arguments: Mapping[str, Any] = field(default_factory=dict)
    description: str = ""
    requires_approval: bool = False


@dataclass
class AgentRunResult:
    status: str
    completed: list = field(default_factory=list)
    failed_step: int | None = None
    message: str = ""


class AgentExecutor:
    """Execute a finite plan using a strict action registry."""

    def __init__(
        self,
        actions: Mapping[str, Callable[..., Any]],
        supervisor: TaskSupervisor | None = None,
        approve: Callable[[AgentStep], bool] | None = None,
        progress: Callable[[int, int, AgentStep], None] | None = None,
        max_steps: int = 100,
    ):
        self.actions = dict(actions)
        self.supervisor = supervisor or TaskSupervisor()
        self.approve = approve or (lambda step: False)
        self.progress = progress or (lambda index, total, step: None)
        self.max_steps = max(1, min(1000, int(max_steps)))

    def stop(self):
        self.supervisor.stop()

    def pause(self):
        self.supervisor.pause()

    def resume(self):
        self.supervisor.resume()

    def run(self, steps):
        # Bound even generator-based plans so a faulty planner cannot exhaust RAM.
        plan = list(islice(iter(steps), self.max_steps + 1))
        if len(plan) > self.max_steps:
            return AgentRunResult(
                "rejected", message=f"Plan exceeds the {self.max_steps}-step safety limit."
            )
        completed = []
        for index, step in enumerate(plan, start=1):
            if not isinstance(step, AgentStep):
                return AgentRunResult(
                    "rejected", completed, index,
                    "Plans must contain structured AgentStep objects."
                )
            if self.supervisor.stopped:
                return AgentRunResult("stopped", completed, index, "Stop requested.")
            if not isinstance(step.action, str) or not step.action.strip():
                return AgentRunResult("rejected", completed, index, "Each step needs a non-empty action name.")
            if not isinstance(step.arguments, Mapping):
                return AgentRunResult("rejected", completed, index, "Step arguments must be a mapping.")
            handler = self.actions.get(step.action)
            if handler is None:
                return AgentRunResult(
                    "rejected", completed, index,
                    f"Action is not registered: {step.action}"
                )
            if step.requires_approval and not self.approve(step):
                return AgentRunResult(
                    "approval_denied", completed, index,
                    f"Approval was not granted: {step.description or step.action}"
                )
            if not self.supervisor.wait_for_permission():
                return AgentRunResult("stopped", completed, index, "Stop requested.")
            if self.supervisor.stopped:
                return AgentRunResult("stopped", completed, index, "Stop requested.")
            self.progress(index, len(plan), step)
            try:
                result = handler(**dict(step.arguments))
            except Exception as error:
                return AgentRunResult(
                    "failed", completed, index,
                    f"{step.action} failed: {type(error).__name__}: {error}"
                )
            completed.append({"action": step.action, "result": result})
        return AgentRunResult("completed", completed, message="All planned steps completed.")
