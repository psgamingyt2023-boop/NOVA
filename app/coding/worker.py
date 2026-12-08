"""Persistent, stoppable coding loop for NOVA Code Studio.

The loop keeps asking the configured coding route to repair its structured
project output until it passes NOVA's static validators, the user stops it, or
the bounded iteration budget is reached. It never executes generated code.
"""
from threading import Event

from PySide6.QtCore import QThread, Signal

from app.coding.project_builder import ProjectSpecError, build_project_prompt, parse_project_spec
from app.brain import BrainRequest, ModelRole, NOVABrain
from app.brain.provider_adapter import StructuredCodingRouter


class CodeProjectWorker(QThread):
    completed = Signal(str, object)
    failed = Signal(str)
    progress = Signal(str)

    MAX_ITERATIONS = 8

    def __init__(self, task, parent=None, max_iterations=None):
        super().__init__(parent)
        self.task = str(task)
        self.max_iterations = max(1, min(
            self.MAX_ITERATIONS,
            int(max_iterations or self.MAX_ITERATIONS),
        ))
        self._cancelled = Event()

    def cancel(self):
        self._cancelled.set()

    def _generate(self, prompt, iteration):
        if self._cancelled.is_set():
            return None, None
        router = StructuredCodingRouter()
        brain = NOVABrain(router)
        result = brain.respond(
            BrainRequest(
                prompt,
                conversation_id="code-studio",
                channel="coding",
            ),
            role=ModelRole.CODER,
        )
        if self._cancelled.is_set():
            return None, None
        if result.status != "completed":
            raise ProjectSpecError(
                result.text or "The coding model could not complete the request."
            )
        return router.last_provider, result.text

    def run(self):
        try:
            prompt = build_project_prompt(self.task)
            last_error = None
            for iteration in range(1, self.max_iterations + 1):
                if self._cancelled.is_set():
                    return
                if iteration == 1:
                    self.progress.emit("NOVA is planning the project and generating its first draft...")
                else:
                    self.progress.emit(
                        f"Coding loop · repair pass {iteration}/{self.max_iterations}: "
                        f"addressing the previous validation issue..."
                    )
                request = prompt
                if last_error:
                    request += (
                        "\n\nNOVA's previous draft failed static validation. "
                        "Fix the issue and return the COMPLETE corrected project JSON, "
                        "not a patch. Validation feedback:\n"
                        + last_error[:1800]
                    )
                provider, response = self._generate(request, iteration)
                if self._cancelled.is_set():
                    return
                try:
                    spec = parse_project_spec(response)
                except ProjectSpecError as error:
                    last_error = str(error)
                    self.progress.emit(
                        f"Draft {iteration} needs repair: {last_error[:220]}"
                    )
                    continue
                if self._cancelled.is_set():
                    return
                self.progress.emit(
                    f"Project passed NOVA's static validation on iteration {iteration}."
                )
                self.completed.emit(provider or "Configured coding provider", spec)
                return
            if not self._cancelled.is_set():
                raise ProjectSpecError(
                    f"NOVA reached its {self.max_iterations}-iteration repair budget. "
                    f"Last validation issue: {last_error or 'No valid project was returned.'}"
                )
        except Exception as error:
            if not self._cancelled.is_set():
                self.failed.emit(str(error))
