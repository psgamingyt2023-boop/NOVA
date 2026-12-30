"""A scheduled read job: read inside a named folder, and summarise what it read.

His third answer: scheduled work counts as unattended, but it may only read and
summarise, never act. So this job can list, read and write a summary into NOVA's
own scratch folder, and nothing else. It asks RunWindow first, so the switch, the
idle rule and the mode all apply before a single file is opened.

The summary is a local, mechanical digest - names, sizes, dates, first lines. No
model is called, because a model call is an outbound request and the egress rule
in AUTONOMY_FLOOR.md §4 has not been built yet. Calling this an AI summary would
be a lie, so it is called a digest everywhere it appears.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ultron.autonomy.actions import AutonomyActions, Refused
from ultron.autonomy.control import CONTROL, StopControl
from ultron.autonomy.egress import EgressGate
from ultron.autonomy.idle import RunWindow
from ultron.autonomy.log import ActionLogError

#: A file bigger than this is named in the digest but not opened.
MAX_FILE_BYTES = 512_000
#: How many files one job will open.
MAX_FILES = 40


@dataclass
class JobResult:
    ran: bool
    reason: str
    summary: str = ""
    read_files: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    summary_path: str = ""

    def line(self) -> str:
        if not self.ran:
            return f"did not run: {self.reason}"
        return f"ran: {len(self.read_files)} files read, summary at {self.summary_path}"


def digest(texts: list[tuple[str, str]]) -> str:
    """A plain summary of what was read: no model, no network, no guessing."""
    lines = [f"{len(texts)} files read"]
    for name, text in texts:
        first = ""
        for candidate in text.splitlines():
            if candidate.strip():
                first = candidate.strip()[:120]
                break
        words = len(text.split())
        lines.append(f"- {name}: {words} words" + (f", starts \"{first}\"" if first else ""))
    return "\n".join(lines)


class ReadJob:
    """One scheduled pass over one folder."""

    def __init__(
        self,
        actions: AutonomyActions,
        window: RunWindow,
        summariser: Callable[[list[tuple[str, str]]], str] | None = None,
        control: StopControl | None = None,
        egress: EgressGate | None = None,
    ) -> None:
        self.actions = actions
        self.window = window
        self.summariser = summariser or digest
        #: The stop button, and the automatic stop when he sits down.
        self.control = control or CONTROL
        #: The only way text from his files may leave this machine.
        self.egress = egress

    def _stopped(self, why: str) -> JobResult:
        self.control.end({"stopped": why}, stopped_by=why)
        return JobResult(False, f"stopped: {why}")

    def _not_started(self, why: str) -> JobResult:
        """A run that opened nothing still has to leave the row telling the truth."""
        self.control.end({"refused": why}, stopped_by=why)
        return JobResult(False, why)

    def run(self, folder: str | os.PathLike[str], *, scheduled: bool = True) -> JobResult:
        allowed, why = self.window.may_run(scheduled=scheduled, kind="read")
        if not allowed:
            return JobResult(False, why)
        self.control.begin(str(folder))
        try:
            return self._read(folder, scheduled=scheduled)
        finally:
            # Whatever happened - a refusal, a crash mid-folder - the row must never
            # be left saying "running" with a stop button that has nothing to stop.
            if self.control.state.running:
                self.control.end({"stopped": "the run ended early"}, stopped_by="the run ended early")

    def _read(self, folder: str | os.PathLike[str], *, scheduled: bool = True) -> JobResult:
        if self.actions.settings.mode != "allowed":
            # Ask-first would need a card per file, which is not a summary, it is a
            # queue of interruptions. Scheduled reads wait for allowed-work-only.
            return self._not_started("scheduled reads run in \"allowed work only\" mode, so nothing was opened")

        try:
            listing = self.actions.list_folder(folder)
        except Refused as exc:
            return self._not_started(str(exc))

        texts: list[tuple[str, str]] = []
        skipped: list[str] = []
        for entry in listing["entries"]:
            # Between files: the stop button, and him coming back to the PC.
            if self.control.should_stop():
                return self._stopped(self.control.reason or "stopped")
            if not self.window.idle.is_away():
                return self._stopped("you came back to the PC")
            if entry["is_dir"]:
                continue
            if len(texts) >= MAX_FILES:
                skipped.append(f"{entry['name']} (over the {MAX_FILES} file limit)")
                continue
            if entry["size"] is not None and entry["size"] > MAX_FILE_BYTES:
                skipped.append(f"{entry['name']} (too large to open)")
                continue
            path = Path(listing["path"]) / entry["name"]
            try:
                texts.append((entry["name"], self.actions.read_text(path)))
                self.control.note_file()
            except Refused as exc:
                skipped.append(f"{entry['name']} ({exc})")
            except (OSError, UnicodeDecodeError) as exc:
                skipped.append(f"{entry['name']} (could not be read: {exc})")

        summary = self.summariser(texts)
        # A real summary needs the egress gate; without one it stays a digest.
        if self.egress is not None and texts:
            joined = "\n\n".join(f"# {name}\n{text}" for name, text in texts)
            result = self.egress.summarise(joined)
            if result.sent:
                summary = result.text + f"\n\n(from {len(texts)} files; sent only to the provider you configured)"
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = self.actions.scratch / "summaries" / f"{stamp}-{Path(str(folder)).name or 'folder'}.md"
        try:
            # Scratch needs no card, and the write is logged like any other.
            self.actions.write_text(target, summary + ("\n\nSkipped:\n" + "\n".join(f"- {s}" for s in skipped) if skipped else "") + "\n")
        except ActionLogError as exc:
            why = f"read {len(texts)} files but could not write the summary: {exc}"
            self.control.end({"error": why}, stopped_by=why)
            return JobResult(False, why, summary, [n for n, _ in texts], skipped)

        self.control.end({"summary_path": str(target), "files": len(texts)})
        return JobResult(
            ran=True,
            reason="read only, while you were away" if not scheduled else "a scheduled read, read only",
            summary=summary,
            read_files=[name for name, _ in texts],
            skipped=skipped,
            summary_path=str(target),
        )
