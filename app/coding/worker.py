"""Background worker for NOVA Code Studio project generation."""
from threading import Event

from PySide6.QtCore import QThread, Signal

from app.coding.project_builder import ProjectSpecError, build_project_prompt, parse_project_spec
from app.intelligence.providers import ask_structured_code_ensemble


class CodeProjectWorker(QThread):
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
            provider, response = ask_structured_code_ensemble(prompt)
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
                provider, response = ask_structured_code_ensemble(repair_prompt)
                if self._cancelled.is_set():
                    return
                spec = parse_project_spec(response)
            if not self._cancelled.is_set():
                self.completed.emit(provider, spec)
        except Exception as error:
            if not self._cancelled.is_set():
                self.failed.emit(str(error))
