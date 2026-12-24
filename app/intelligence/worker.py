from PySide6.QtCore import QThread, Signal
from threading import Event

from app.brain import BrainRequest, NOVABrain
from app.brain.desktop_tools import build_desktop_registry
from app.brain.provider_adapter import NOVAEngineRouter
from app.brain.tool_router import ToolCallingRouter
from app.intelligence.providers import stream_chat
from app.intelligence.vision import read_screenshot


class AIRequestWorker(QThread):
    completed = Signal(str, str)
    failed = Signal(str)
    # One list of ToolCall objects and the registry they belong to, so the window can
    # ask him and then run exactly the calls he said yes to.
    needs_approval = Signal(object, object)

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
            registry = build_desktop_registry(include_actions=True)
            self.brain = NOVABrain(router, tools=registry)
            # The conversation so far, so an action turn is not an amnesiac turn.
            self.brain.seed_conversation("desktop-chat", self.history)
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
                # He is asked, in the window he is already looking at, and the calls he
                # approves are run from there. Before this, an action-shaped turn ended
                # with a pointer to another tab and nothing happened.
                self.needs_approval.emit(list(result.pending_approvals), registry)
                return
            if result.status != "completed":
                self.failed.emit(result.text or "NOVA could not complete the request.")
                return
            self.completed.emit(router.last_provider, result.text)
        except Exception as error:
            if not self._cancelled.is_set():
                self.failed.emit(str(error))


class FastChatWorker(QThread):
    """One streamed provider call for an ordinary conversational turn.

    This is the path a plain question takes. It skips the brain's tool rounds,
    the specialist prompt and the ensemble, because none of them can help a
    question that needs no tools, and each one costs a round trip before the
    first word appears on screen.
    """

    delta = Signal(str)
    completed = Signal(str, str)
    failed = Signal(str)

    def __init__(self, prompt, history=None, parent=None):
        super().__init__(parent)
        self.prompt = prompt
        self.history = list(history or [])
        self._cancelled = Event()

    def cancel(self):
        self._cancelled.set()

    def _emit_delta(self, piece):
        if piece and not self._cancelled.is_set():
            self.delta.emit(piece)

    def run(self):
        try:
            if self._cancelled.is_set():
                return
            provider, text = stream_chat(
                self.prompt, history=self.history, on_delta=self._emit_delta
            )
            if self._cancelled.is_set():
                return
            self.completed.emit(provider, text)
        except Exception as error:                              # noqa: BLE001
            if not self._cancelled.is_set():
                self.failed.emit(str(error))


class ScreenshotReadWorker(QThread):
    """Read one screenshot off the UI thread and hand back the answer."""

    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, image_bytes, mime="image/png", question="", parent=None):
        super().__init__(parent)
        self.image_bytes = image_bytes
        self.mime = mime
        self.question = question

    def run(self):
        try:
            self.completed.emit(read_screenshot(self.image_bytes, self.mime, self.question))
        except Exception as error:                             # noqa: BLE001
            self.failed.emit(f"{type(error).__name__}: {error}")


class ScreenshotFixWorker(QThread):
    """Turn one screenshot's error plus one file into a proposed correction."""

    completed = Signal(str, str)          # path, corrected content ("" when none)
    failed = Signal(str)

    def __init__(self, path, error_line, cause, content, parent=None):
        super().__init__(parent)
        self.path = str(path)
        self.error_line = error_line
        self.cause = cause
        self.content = content

    def run(self):
        try:
            from app.intelligence.providers import ask_ai
            from app.intelligence.vision import build_fix_prompt, extract_fixed_file

            answer = ask_ai(build_fix_prompt(
                self.error_line, self.cause, self.path, self.content))
            self.completed.emit(self.path, extract_fixed_file(answer))
        except Exception as error:                             # noqa: BLE001
            self.failed.emit(f"{type(error).__name__}: {error}")
