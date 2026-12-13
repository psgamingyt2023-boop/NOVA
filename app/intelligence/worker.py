from PySide6.QtCore import QThread, Signal
from threading import Event

from app.brain import BrainRequest, NOVABrain
from app.brain.desktop_tools import build_desktop_registry
from app.brain.provider_adapter import NOVAEngineRouter
from app.brain.tool_router import ToolCallingRouter


class AIRequestWorker(QThread):
    completed = Signal(str, str)
    failed = Signal(str)

    def __init__(self, prompt, history=None, parent=None):
        super().__init__(parent)
        self.prompt = prompt
        self.history = list(history or [])
        self._cancelled = Event()
        self.brain = None

    def cancel(self):
        """Suppress results from an in-flight request; urllib itself is not interruptible."""
        self._cancelled.set()
        if self.brain is not None:
            self.brain.stop()

    def run(self):
        try:
            if self._cancelled.is_set():
                return
            # Tool calling is layered on top of the existing engine: ordinary chat
            # still goes through NOVAEngine, and only action-shaped requests reach
            # the provider that can return tool calls. The chat path registers the
            # read-only desktop tools; anything that changes the PC stays in the
            # reviewed desktop task flow until approval is wired into this window.
            router = ToolCallingRouter(NOVAEngineRouter(history=self.history))
            self.brain = NOVABrain(
                router, tools=build_desktop_registry(include_actions=False)
            )
            result = self.brain.respond(
                BrainRequest(
                    self.prompt,
                    conversation_id="desktop-chat",
                    channel="voice-or-text",
                )
            )
            if self._cancelled.is_set():
                return
            if result.status == "approval_required":
                names = ", ".join(
                    call.name for call in result.pending_approvals
                ) or "an action"
                self.failed.emit(
                    "NOVA needs your approval before it can continue: " + names
                    + ". Use the desktop task tab for reviewed actions."
                )
                return
            if result.status != "completed":
                self.failed.emit(result.text or "NOVA could not complete the request.")
                return
            self.completed.emit(router.last_provider, result.text)
        except Exception as error:
            if not self._cancelled.is_set():
                self.failed.emit(str(error))
