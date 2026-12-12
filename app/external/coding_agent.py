"""An agent that does the work in the user's real applications.

The shape is what a person would do: open the project in the editor, open a
terminal, change files, run the project, read what comes back, fix it.

Two decisions worth stating plainly:

  * Files are changed through NOVA's own workspace engine, not by typing into the
    editor. The engine has the safety floor, the syntax check and the diff; typing
    into VS Code has none of those, and a keystroke can land in the wrong window.
    The editor is opened on the exact line that changed so the user watches it
    happen where he works.
  * Commands run in a visible terminal through the fixed-argv runner, and every
    one of them is classified by the safety floor first. A command the floor
    denies is never sent to the terminal, whatever the model asked for.

So this class is a supervisor: it owns the external choreography and delegates the
thinking to the existing harness, whose loop already maps, plans, edits and
verifies.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

from app.external import apps
from app.external.driver import PlatformUnsupported, UiDriver
from app.external.guard import ExternalAction, ExternalGuard


@dataclass
class ExternalRun:
    task: str
    status: str = "idle"
    steps: list[str] = field(default_factory=list)
    opened: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    error: str = ""

    def note(self, line: str) -> None:
        self.steps.append(str(line))


class ExternalCodingAgent:
    """Open the tools, keep them in step with the harness, report honestly."""

    def __init__(self, repo: str, driver: UiDriver, guard: ExternalGuard,
                 coder: Optional[object] = None,
                 editor: Optional[apps.AppProfile] = None,
                 terminal: Optional[apps.AppProfile] = None,
                 opener: Optional[Callable[..., str]] = None) -> None:
        self.repo = str(Path(repo).expanduser().resolve())
        self.driver = driver
        self.guard = guard
        self.coder = coder
        self.editor = editor or apps.PROFILES["vscode"]
        self.terminal = terminal or apps.PROFILES["terminal"]
        self.opener = opener or apps.open_in_editor
        self.last_run: Optional[ExternalRun] = None

    # -- capability --------------------------------------------------------
    def available(self) -> tuple[bool, str]:
        if not self.driver.available():
            return False, self.driver.why_unavailable()
        if not apps.is_installed(self.editor):
            return False, (f"{self.editor.label} is not installed on this machine. "
                           f"NOVA will not fake an editor.")
        return True, "Ready."

    # -- external steps ----------------------------------------------------
    def open_workspace(self) -> list[str]:
        """Open the project in the editor. Returns what was actually opened."""
        opened: list[str] = []
        result = self.guard.run(
            ExternalAction(kind="open_app", target=self.repo, app=self.editor.label),
            lambda: self.opener(self.repo),
        )
        opened.append(str(result))
        if apps.is_installed(self.terminal):
            try:
                self.guard.run(
                    ExternalAction(kind="open_app", target=self.repo,
                                   app=self.terminal.label),
                    lambda: apps.launch(self.terminal, [], cwd=self.repo),
                )
                opened.append(f"Opened {self.terminal.label} in {self.repo}.")
            except Exception as error:                          # noqa: BLE001
                opened.append(f"The terminal did not open: {error}")
        return opened

    def show_change(self, path: str, line: int = 1) -> str:
        """Put the editor on the line that just changed."""
        target = path if Path(path).is_absolute() else str(Path(self.repo) / path)
        return str(self.guard.run(
            ExternalAction(kind="focus_window", target=target, app=self.editor.label,
                           detail="show the changed line"),
            lambda: self.opener(target, line),
        ))

    def run_command(self, command: str, runner: Optional[Callable[[str], str]] = None) -> str:
        """Run a project command, floor first, in the visible terminal."""
        def perform() -> str:
            if runner is not None:
                return runner(command)
            raise PlatformUnsupported(
                "Running a command in the terminal needs the project's own runner.")

        output = self.guard.run(
            ExternalAction(kind="run_command", target=command, app=self.terminal.label,
                           detail="run in the project folder"),
            perform,
        )
        return str(output)

    # -- the whole job -----------------------------------------------------
    def run(self, task: str) -> ExternalRun:
        result = ExternalRun(task=str(task))
        ready, why = self.available()
        if not ready:
            result.status = "blocked"
            result.error = why
            self.last_run = result
            return result
        if self.coder is None:
            result.status = "blocked"
            result.error = "No coding loop was attached."
            self.last_run = result
            return result

        try:
            for line in self.open_workspace():
                result.opened.append(line)
                result.note(line)
        except Exception as error:                              # noqa: BLE001
            result.status = "blocked"
            result.error = f"The workspace would not open: {error}"
            self.last_run = result
            return result

        def on_event(event: dict) -> None:
            stage = str(event.get("stage", ""))
            if stage == "edit":
                path = str(event.get("path", "") or "")
                result.note("Changed " + path)
                try:
                    result.note(self.show_change(path))
                except Exception as error:                      # noqa: BLE001
                    result.note(f"The editor did not follow: {error}")
            elif stage == "act":
                result.note("Model asked for " + str(event.get("target", ""))[:120])
            elif stage == "output":
                result.note("Command output arrived")

        harness = getattr(self.coder, "harness", None)
        if harness is not None:
            previous = harness.on_event
            harness.on_event = lambda event: (previous(event) if previous else None,
                                              on_event(event))[0]

        try:
            coding = self.coder.run(task)
        except Exception as error:                              # noqa: BLE001
            result.status = "failed"
            result.error = str(error)[:400]
            self.last_run = result
            return result

        result.status = str(getattr(coding, "status", "failed"))
        for change in getattr(coding, "changes", []) or []:
            result.commands.append(getattr(change, "path", ""))
        self.last_run = result
        return result
