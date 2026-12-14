"""Run the live diagnostics off the UI thread.

Every check that touches the outside world - a provider, the microphone, the
screen, a calendar feed - is here rather than on the UI thread, because a check
that waits eight seconds for a provider must not freeze the window it is
checking.
"""
from PySide6.QtCore import QThread, Signal


class DiagnosticsWorker(QThread):
    completed = Signal(object)          # list[health.Check]
    failed = Signal(str)

    def __init__(self, options=None, parent=None):
        super().__init__(parent)
        self.options = dict(options or {})

    def run(self):
        try:
            from app.core.health import run_diagnostics
            from app.intelligence.providers import ping_each, provider_status

            options = dict(self.options)
            live = options.pop("live_ping", True)
            if options.get("provider_rows") is None:
                if live:
                    try:
                        options["provider_rows"] = ping_each(timeout=8)
                    except Exception:                          # noqa: BLE001
                        options["provider_rows"] = []
                else:
                    options["provider_rows"] = []
            if options.get("status") is None:
                options["status"] = provider_status()
            self.completed.emit(list(run_diagnostics(**options)))
        except Exception as error:                             # noqa: BLE001
            self.failed.emit(f"{type(error).__name__}: {error}")
