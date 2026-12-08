"""Background worker for NOVA Code Studio project generation."""
from threading import Event

from PySide6.QtCore import QThread, Signal

from app.coding.project_builder import ProjectSpecError, build_project_prompt, parse_project_spec
from app.brain import BrainRequest, ModelRole, NOVABrain
from app.brain.provider_adapter import StructuredCodingRouter


class CodeProjectWorker(QThread):
    @staticmethod
    def _generate(prompt):
        router = StructuredCodingRouter()
        brain = NOVABrain(router)
        result = brain.respond(
            BrainRequest(prompt, conversation_id="code-studio", channel="coding"),
            role=ModelRole.CODER,
        )
        if result.status != "completed":
            raise ProjectSpecError(result.text or "The coding model could not complete the request.")
        return router.last_provider, result.text

    completed = Signal(str, object)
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
            prompt = build_project_prompt(self.task)
            provider, response = self._generate(prompt)
            if self._cancelled.is_set():
                return
            try:
                spec = parse_project_spec(response)
            except ProjectSpecError as first_error:
                # One bounded repair attempt using the validator's concrete error.
                repair_prompt = (
                    prompt
                    + "\n\nYour previous JSON failed NOVA's static validation: "
                    + str(first_error)[:1200]
                    + "\nRegenerate the complete project as corrected JSON only."
                )
                provider, response = self._generate(repair_prompt)
                if self._cancelled.is_set():
                    return
                spec = parse_project_spec(response)
            if not self._cancelled.is_set():
                self.completed.emit(provider, spec)
        except Exception as error:
            if not self._cancelled.is_set():
                self.failed.emit(str(error))
