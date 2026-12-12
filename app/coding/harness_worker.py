"""Background worker for the verified coding harness.

The harness reports every stage as a dict: map, plan, think, act, tests, install,
checkpoint, escalate, result. This worker forwards each one to the UI thread so the
activity feed and the status line update while the work is happening, and it keeps
one cancel path: stop() reaches the harness immediately and kills a running test
command, so a stop lands mid-step instead of at the end of the run.
"""
from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from app.coding.stream_decode import CodeFragmentDecoder
from nova_coding import NOVACoder


class CodeHarnessWorker(QThread):
    event = Signal(object)        # one harness event dict
    delta = Signal(str)           # assistant text, exactly as the model sent it
    code_delta = Signal(str)      # the code a streamed tool call carries
    stream_file = Signal(str)     # the file that streamed call is writing
    completed = Signal(object)    # CodingResult
    failed = Signal(str)

    def __init__(self, repo, task, parent=None, approve=None):
        super().__init__(parent)
        self.repo = str(repo)
        self.task = str(task)
        self.coder = None
        self._cancelled = False
        # approve(action, detail) -> bool. When spoken approval is on this is the
        # out-loud question; when it is None nothing destructive runs at all.
        self.approve = approve

    def cancel(self):
        """Stop now: the harness kills a running command within a second."""
        self._cancelled = True
        if self.coder is not None:
            self.coder.harness.stop()

    def run(self):
        decoders = {}

        def on_delta(piece):
            # Every character here came off the wire just now.
            self.delta.emit(str(piece))

        def on_tool_delta(fragment, index, started):
            decoder = decoders.get(index)
            if started or decoder is None:
                decoder = CodeFragmentDecoder()
                decoders[index] = decoder
            text = decoder.feed(fragment)
            path = decoder.path()
            if path:
                self.stream_file.emit(path)
            if text:
                self.code_delta.emit(text)

        try:
            # Work roots are exactly this folder. The safety floor refuses every
            # write outside it and every system path, whatever the model asks for.
            self.coder = NOVACoder(
                repo=self.repo,
                on_event=self.event.emit,
                approve=self.approve,
                # With an approver wired, destructive steps ask; without one they
                # are refused rather than run. Edits stay reversible either way.
                require_approval="writes" if self.approve else "never",
                work_roots=(self.repo,),
                checkpoint=True,
                on_delta=on_delta,
                on_tool_delta=on_tool_delta,
            )
            if self._cancelled:
                self.coder.harness.stop()
            result = self.coder.run(self.task)
            if self._cancelled:
                result.status = "failed"
                result.error = "Stopped by the user before the work was verified."
            self.completed.emit(result)
        except Exception as error:
            self.failed.emit(str(error)[:600])
