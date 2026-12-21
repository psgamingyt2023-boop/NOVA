"""A goal becomes a numbered plan, and the plan runs one step at a time.

What makes this a task runner and not a chat answer:

  - the plan is written down before anything runs, with the tool each step will
    use, and it is shown to the user first;
  - the planner may only choose from the real tool list. An unknown tool is a
    hard failure with the name in the message, never a guess;
  - steps run in order, one at a time, and every step keeps its own status,
    result and error, so the run is resumable from the first unfinished step;
  - anything that deletes, overwrites, sends, spends or changes a setting stops
    and asks, showing exactly what it will do;
  - a failing step gets one retry with the error kept, then the run pauses and
    names the step. A step is never skipped and never reported as success;
  - every step is in the audit log, and `history()` is what the "What NOVA did"
    view shows for one run.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

PENDING = "pending"
# A step that will not run because he stopped the run, and the run itself.
CANCELLED = "cancelled"
RUNNING = "running"
DONE = "done"
FAILED = "failed"
WAITING = "needs_confirmation"
PAUSED = "paused"
FINISHED = "finished"

# Risk levels that must be confirmed before the step runs, by name as well as by
# the registry's own risk, so a new tool cannot slip through unreviewed.
GATED_TOOLS = {"move_file", "copy_file", "send_hotkey", "type_text", "click_screen"}
GATED_RISKS = {"sensitive", "destructive"}
OUTWARD_TOOLS = {"send_email", "send_message", "purchase", "pay", "delete_file"}


# Steps that still stop and ask inside an approved plan: a decision that is his, not
# a routine step. Nothing is added here to make autonomy easier.
ALWAYS_ASK_TOOLS = {"send_email", "send_message", "purchase", "pay", "delete_file",
                    "send_hotkey_admin"}


# What a failure means, in the words he would use. The technical error is kept
# underneath for the log; this is the line he reads.
PLAIN_FAILURES = (
    ("StepVerificationFailed", "nothing changed on screen, so the step did not work"),
    ("FileNotFoundError", "the file or folder was not there"),
    ("FileExistsError", "something was already there and NOVA will not overwrite it"),
    ("PermissionError", "Windows would not allow it"),
    ("TimeoutError", "it took too long and was stopped"),
    ("ConnectionError", "it could not reach the network"),
)


def plain_failure(error: str) -> str:
    """Turn a stored error into one plain sentence about what went wrong."""
    text = str(error or "").strip()
    if not text:
        return "it failed, and no reason was recorded"
    name, _, detail = text.partition(":")
    for key, sentence in PLAIN_FAILURES:
        if key.casefold() in name.casefold():
            return sentence
    detail = detail.strip()
    if detail:
        return detail[:200].rstrip(".").lower()
    return "it failed without saying why"


# How a step reads out loud. The tool name is for the log; this is for him.
_SPEECH_VERBS = {
    "move_file": "moving {name} to {where}",
    "copy_file": "copying {name} to {where}",
    "delete_file": "deleting {name}",
    "open_app": "opening {app}",
    "open_file": "opening {name}",
    "read_file": "reading {name}",
    "write_file": "writing {name}",
    "create_folder": "making the folder {where}",
    "list_folder": "looking in {where}",
    "search_files": "searching for {name}",
    "send_email": "sending the email",
    "send_message": "sending the message",
    "run_command": "running a command",
    "type_text": "typing on screen",
    "click_screen": "clicking on screen",
    "send_hotkey": "pressing keys",
}


def _short(value, fallback=""):
    text = str(value or "").replace("\\", "/").rstrip("/")
    if not text:
        return fallback
    return text.rsplit("/", 1)[-1] or text


def step_speech(step) -> str:
    """What one step is doing, in the words he would use for it."""
    args = step.args if isinstance(step.args, dict) else {}
    name = _short(args.get("source") or args.get("path") or args.get("file")
                  or args.get("name") or args.get("query"), "the file")
    where = _short(args.get("destination") or args.get("folder") or args.get("target")
                   or args.get("directory"), "that folder")
    app = str(args.get("app") or args.get("application") or args.get("command")
              or "the app")
    destination = str(args.get("destination") or args.get("target") or "")
    if destination and where == name:
        # "moving invoice.pdf to invoice.pdf" says nothing; the folder is the news.
        parent = destination.replace("\\", "/").rstrip("/").rsplit("/", 1)[0]
        folder = parent.rsplit("/", 1)[-1] if parent else ""
        if folder:
            where = folder
    shape = _SPEECH_VERBS.get(step.tool)
    if shape is None:
        return step.tool.replace("_", " ")
    try:
        return shape.format(name=name, where=where, app=app)
    except (KeyError, IndexError):
        return step.tool.replace("_", " ")


def progress_sentence(plan) -> str:
    """One line for the front screen: where the run is, said plainly."""
    total = len(plan.steps)
    step = plan.next_step()
    if plan.status == CANCELLED:
        return "Stopped after %d of %d steps." % (plan.done_count(), total)
    if step is None or plan.status == FINISHED:
        return "Finished, %d of %d steps." % (plan.done_count(), total)
    doing = step_speech(step)
    if plan.status == PAUSED:
        return "Stopped at step %d of %d, %s." % (step.index + 1, total, doing)
    return "Step %d of %d: %s." % (step.index + 1, total, doing)


def status_answer(plan, now=None) -> str:
    """What "what are you doing" answers, from the run itself and nothing else."""
    if plan is None:
        return ""
    now = time.time() if now is None else float(now)
    total = len(plan.steps)
    step = plan.next_step()
    if plan.status == CANCELLED:
        return "I stopped that run after %d of %d steps." % (plan.done_count(), total)
    if step is None or plan.status == FINISHED:
        return "That run is done, sir: %d of %d steps." % (plan.done_count(), total)
    elapsed = max(0, int(now - (plan.created_at or now)))
    if elapsed < 60:
        span = "%d seconds" % elapsed
    else:
        minutes = elapsed // 60
        span = "%d minute%s" % (minutes, "" if minutes == 1 else "s")
    head = "I am on step %d of %d, %s" % (step.index + 1, total, step_speech(step))
    if plan.status == PAUSED:
        return head + ", and I am waiting for your yes. It has been %s." % span
    return head + ". It has been going %s." % span


class StepVerificationFailed(Exception):
    """A step that should have changed the screen did not."""


class PlanError(Exception):
    """The goal could not become a plan, with a reason the user can act on."""


@dataclass
class Step:
    index: int
    tool: str
    args: dict = field(default_factory=dict)
    why: str = ""
    status: str = PENDING
    result: str = ""
    error: str = ""
    attempts: int = 0
    note: str = ""          # what the look-before/look-after check saw

    def describe(self) -> str:
        parts = ", ".join("%s=%s" % (key, value) for key, value in self.args.items())
        return "%d. %s(%s)" % (self.index + 1, self.tool, parts)


@dataclass
class Plan:
    plan_id: str
    goal: str
    steps: list
    status: str = PENDING
    source: str = "typed"
    created_at: float = field(default_factory=time.time)
    note: str = ""
    # He approved this whole plan once, so routine steps run without stopping. A
    # decision that is still his - sending to someone, spending, a delete that has no
    # way back, anything needing admin - stops anyway.
    autonomous: bool = False

    @property
    def numbered(self) -> list:
        return [step.describe() for step in self.steps]

    def next_step(self) -> Optional[Step]:
        """The first step that still has to run. A stopped step never comes back."""
        for step in self.steps:
            if step.status not in (DONE, CANCELLED):
                return step
        return None

    def done_count(self) -> int:
        return sum(1 for step in self.steps if step.status == DONE)


class PlanStore:
    """Plans and steps on disk, so a closed window does not lose a half-done run."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path))
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS plans (plan_id TEXT PRIMARY KEY, goal TEXT, "
            "status TEXT, source TEXT, note TEXT, created_at REAL, autonomous INTEGER)")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS steps (plan_id TEXT, idx INTEGER, tool TEXT, "
            "args TEXT, why TEXT, status TEXT, result TEXT, error TEXT, attempts INTEGER, "
            "note TEXT, PRIMARY KEY (plan_id, idx))")
        try:
            self._db.execute("ALTER TABLE steps ADD COLUMN note TEXT")
        except sqlite3.Error:
            pass                    # already there
        try:
            self._db.execute("ALTER TABLE plans ADD COLUMN autonomous INTEGER")
        except sqlite3.Error:
            pass                    # already there
        self._db.commit()

    def save(self, plan: Plan) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO plans (plan_id, goal, status, source, note, "
            "created_at, autonomous) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (plan.plan_id, plan.goal, plan.status, plan.source, plan.note,
             plan.created_at, int(bool(plan.autonomous))))
        for step in plan.steps:
            self._db.execute(
                "INSERT OR REPLACE INTO steps (plan_id, idx, tool, args, why, status, "
                "result, error, attempts, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (plan.plan_id, step.index, step.tool, json.dumps(step.args), step.why,
                 step.status, step.result, step.error, step.attempts, step.note))
        self._db.commit()

    def load(self, plan_id: str) -> Optional[Plan]:
        row = self._db.execute(
            "SELECT plan_id, goal, status, source, note, created_at, autonomous "
            "FROM plans WHERE plan_id = ?", (plan_id,)).fetchone()
        if row is None:
            return None
        steps = []
        for step_row in self._db.execute(
                "SELECT idx, tool, args, why, status, result, error, attempts, note "
                "FROM steps WHERE plan_id = ? ORDER BY idx", (plan_id,)):
            steps.append(Step(index=step_row[0], tool=step_row[1],
                              args=json.loads(step_row[2] or "{}"), why=step_row[3] or "",
                              status=step_row[4] or PENDING, result=step_row[5] or "",
                              error=step_row[6] or "", attempts=step_row[7] or 0,
                              note=step_row[8] or ""))
        return Plan(plan_id=row[0], goal=row[1], steps=steps, status=row[2],
                    source=row[3] or "typed", note=row[4] or "",
                    created_at=row[5] or 0.0, autonomous=bool(row[6]))

    def unfinished(self) -> list:
        rows = self._db.execute(
            "SELECT plan_id FROM plans WHERE status IN (?, ?, ?) ORDER BY created_at DESC",
            (PENDING, RUNNING, PAUSED)).fetchall()
        plans = [self.load(row[0]) for row in rows]
        return [plan for plan in plans if plan is not None]

    def recent(self, limit: int = 20) -> list:
        rows = self._db.execute(
            "SELECT plan_id FROM plans ORDER BY created_at DESC LIMIT ?",
            (max(1, limit),)).fetchall()
        return [plan for plan in (self.load(row[0]) for row in rows) if plan is not None]


def _json_steps(text: str) -> list:
    """Pull the step list out of a model answer, tolerating a code fence."""
    body = str(text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.+?)```", body, re.S)
    if fenced:
        body = fenced.group(1).strip()
    start = body.find("[")
    end = body.rfind("]")
    if start == -1 or end == -1 or end <= start:
        raise PlanError("The planner did not return a list of steps.")
    try:
        steps = json.loads(body[start:end + 1])
    except json.JSONDecodeError as error:
        raise PlanError("The planner's steps were not valid JSON (%s)." % error.msg)
    if not isinstance(steps, list):
        raise PlanError("The planner returned no steps.")
    if not steps:
        raise PlanError("The planner could not find a way to do that with the tools "
                        "NOVA has.")
    return steps


class Planner:
    """Turns a goal into steps, using only tools that exist."""

    def __init__(self, registry, ask: Optional[Callable[[str], str]] = None):
        self.registry = registry
        self.ask = ask

    def specs(self) -> list:
        """Every tool a plan may name, from the registry's own allowlist."""
        tools = getattr(self.registry, "_tools", None)
        if isinstance(tools, dict):
            return list(tools.values())
        return [self.registry.get(row["name"]) for row in self.registry.schemas()]

    def tool_names(self) -> list:
        return sorted(spec.name for spec in self.specs() if spec is not None)

    def prompt(self, goal: str) -> str:
        catalogue = "\n".join(
            "- %s: %s" % (spec.name, spec.description) for spec in self.specs())
        return (
            "You are planning a short sequence of steps for a desktop assistant on "
            "Windows. The user's goal is:\n\n" + goal.strip() + "\n\n"
            "You may only use these tools, and no others:\n" + catalogue + "\n\n"
            "Answer with a JSON array and nothing else. Each element is an object with "
            "\"tool\" (exactly one name from the list), \"args\" (an object with that "
            "tool's arguments) and \"why\" (one short sentence). Use the fewest steps "
            "that finish the job. If the goal cannot be done with these tools, answer "
            "with [] and nothing else."
        )

    def plan(self, goal: str, source: str = "typed") -> Plan:
        goal = str(goal or "").strip()
        if not goal:
            raise PlanError("There is no goal to plan.")
        if self.ask is None:
            raise PlanError("No planner model is available.")
        raw = self.ask(self.prompt(goal))
        steps = []
        for position, item in enumerate(_json_steps(raw)):
            if not isinstance(item, dict):
                raise PlanError("Step %d is not an object." % (position + 1))
            name = str(item.get("tool", "")).strip()
            spec = self.registry.get(name)
            if spec is None:
                raise PlanError(
                    "The plan asked for a tool NOVA does not have: \"%s\". Nothing was run."
                    % (name or "unnamed"))
            args = item.get("args") or {}
            if not isinstance(args, dict):
                raise PlanError("Step %d's arguments are not an object." % (position + 1))
            try:
                checked = spec.validate(args)
            except Exception as error:                         # noqa: BLE001
                raise PlanError("Step %d (%s) has arguments NOVA will not accept: %s"
                                % (position + 1, name, error))
            steps.append(Step(index=position, tool=name, args=dict(checked),
                              why=str(item.get("why", ""))[:200]))
        if not steps:
            raise PlanError("The planner could not find a way to do that with the tools "
                            "NOVA has.")
        return Plan(plan_id="plan-" + uuid.uuid4().hex[:12], goal=goal, steps=steps,
                    source=source)


class Runner:
    """Runs one plan, one step at a time, and never lies about a step."""

    def __init__(self, store: PlanStore, registry, audit=None,
                 on_event: Optional[Callable[[dict], None]] = None,
                 on_confirm: Optional[Callable[[dict], bool]] = None,
                 speak: Optional[Callable[[str], None]] = None,
                 elevation_confirm: Optional[Callable[[str], bool]] = None,
                 screen_check=None, windows_check=None, undo_store=None,
                 action_notifier: Optional[Callable[[str, dict], None]] = None):
        self.store = store
        self.registry = registry
        self.audit = audit
        self.on_event = on_event or (lambda event: None)
        self.on_confirm = on_confirm
        self.speak = speak or (lambda text: None)
        # Asked only for a step that genuinely needs administrator rights.
        self.elevation_confirm = elevation_confirm
        # Injected in tests; in the app they are the real screen and window list.
        self.screen_check = screen_check
        self.windows_check = windows_check
        # Every step that changes a file leaves a way back here, before it runs.
        self.undo_store = undo_store
        # Told before each step runs, so the window can put the action on screen
        # while it happens instead of after. A run he cannot watch is a run he has to
        # trust blindly.
        self.action_notifier = action_notifier

    # -- helpers -----------------------------------------------------------
    def _emit(self, kind: str, plan: Plan, step: Optional[Step] = None, **extra) -> None:
        event = {"kind": kind, "plan_id": plan.plan_id, "goal": plan.goal,
                 "status": plan.status}
        if step is not None:
            event.update({"index": step.index, "tool": step.tool, "args": step.args,
                          "step_status": step.status, "result": step.result,
                          "error": step.error})
        event.update(extra)
        self.on_event(event)

    def _record(self, action: str, target: str, detail: str = "", ok: bool = True) -> None:
        if self.audit is None:
            return
        try:
            self.audit.record(action, target, "allow" if ok else "deny", "task",
                              detail=detail, ok=ok)
        except Exception:                                      # noqa: BLE001
            pass

    def _always_asks(self, step: Step) -> bool:
        """A step that stops even when he has approved the plan."""
        spec = self.registry.get(step.tool)
        risk = str(getattr(spec.risk, "value", spec.risk)).casefold() if spec else ""
        from app.core import elevation

        return (step.tool in ALWAYS_ASK_TOOLS or step.tool in OUTWARD_TOOLS
                or risk == "destructive" or elevation.needs_admin(step.tool))

    def _gated(self, step: Step) -> bool:
        spec = self.registry.get(step.tool)
        risk = str(getattr(spec.risk, "value", spec.risk)).casefold() if spec else ""
        return (step.tool in GATED_TOOLS or step.tool in OUTWARD_TOOLS
                or risk in GATED_RISKS)

    def _announce(self, step: Step) -> None:
        """Say what is about to happen, before it happens."""
        if self.action_notifier is None:
            return
        try:
            self.action_notifier(step.tool, dict(step.args or {}))
        except Exception:                                      # noqa: BLE001
            # A caption must never stop the work it describes.
            pass

    def _run_step(self, step: Step):
        """Run one step, and for a screen action look before and after."""
        from app.core import screen_check

        self._announce(step)
        handler = self.registry.get(step.tool).handler
        if step.tool not in screen_check.VISUAL_TOOLS:
            return handler(**step.args), None
        result, changed, detail = screen_check.before_and_after(
            step.tool, lambda: handler(**step.args),
            capture_fn=self.screen_check, windows_fn=self.windows_check)
        step.note = detail
        return result, changed

    def _roll_back(self, plan: Plan, step: Step) -> str:
        """Put back what a failed step touched, and say what happened."""
        if self.undo_store is None:
            return ""
        from app.core import undo

        put_back = []
        for record in [item for item in self.undo_store.for_plan(plan.plan_id)
                       if item.index == step.index]:
            try:
                message = undo.apply_record(record)
                put_back.append(message)
                self._record("task_rollback", record.describe(), detail=message)
            except undo.UndoError:
                # Nothing of it landed, so there is nothing to put back.
                pass
            except Exception as error:                         # noqa: BLE001
                self._record("task_rollback_blocked", record.describe(),
                             detail="%s: %s" % (type(error).__name__, error), ok=False)
                put_back.append("could not put it back: %s" % error)
            finally:
                self.undo_store.mark_done(record.undo_id)
        return "; ".join(put_back)

    def _note_undo(self, plan: Plan, step: Step) -> None:
        """Write the way back down for a step that changed something."""
        if self.undo_store is None:
            return
        from app.core import undo

        record = undo.record_for_step(plan.plan_id, step.index, step.tool, step.args)
        if record is None:
            return
        try:
            self.undo_store.save(record)
            self._emit("undo_available", plan, step, label=record.label)
        except Exception:                                      # noqa: BLE001
            pass

    def undo_last(self, plan_id: str):
        """Take back the newest step of this run that left a way back.

        Returns (message, record). The record is None when there is nothing to undo,
        and the message then says so rather than leaving him guessing.
        """
        from app.core import undo

        if self.undo_store is None:
            return ("Nothing to undo: this run kept no way back.", None)
        record = self.undo_store.latest_pending(plan_id)
        if record is None:
            return ("Nothing to undo in this run. Screen steps cannot be undone; only "
                    "file moves, copies and new folders can.", None)
        try:
            message = undo.apply_record(record)
        except undo.UndoError as error:
            self._record("undo_blocked", record.describe(), detail=str(error), ok=False)
            return (str(error) + " Nothing was changed.", None)
        except Exception as error:                             # noqa: BLE001
            self._record("undo_failed", record.describe(),
                         detail="%s: %s" % (type(error).__name__, error), ok=False)
            return ("The undo did not work: %s. Nothing else was changed." % error, None)
        self.undo_store.mark_done(record.undo_id)
        self._record("undo", record.describe(), detail=message)
        return (message, record)

    def pending_undo(self, plan_id: str) -> list:
        """The steps of this run that can still be taken back, newest first."""
        if self.undo_store is None:
            return []
        return self.undo_store.for_plan(plan_id, pending_only=True)

    def preview(self, step: Step) -> str:
        spec = self.registry.get(step.tool)
        detail = ", ".join("%s: %s" % (key, value) for key, value in step.args.items())
        return ("Step %d will run %s — %s. It touches something that cannot be undone "
                "by a retry." % (step.index + 1,
                                 getattr(spec, "description", step.tool).split(".")[0],
                                 detail or step.tool))

    # -- running -----------------------------------------------------------
    def start(self, plan: Plan) -> Plan:
        """Write the plan down and show it, before any step runs."""
        self.store.save(plan)
        self._record("task_plan", plan.goal, detail=", ".join(plan.numbered))
        self._emit("plan", plan, steps=plan.numbered)
        return plan

    def run(self, plan_id: str) -> Plan:
        """Run until the plan finishes, pauses or needs a yes."""
        plan = self._begin(plan_id)
        while plan.status == RUNNING:
            plan = self.run_next(plan_id)
        return plan

    def _begin(self, plan_id: str) -> Plan:
        plan = self.store.load(plan_id)
        if plan is None:
            raise PlanError("That run no longer exists.")
        if plan.status in (PENDING, PAUSED):
            plan.status = RUNNING
            self.store.save(plan)
        return plan

    def run_next(self, plan_id: str) -> Plan:
        """Execute exactly one step, then return. The UI calls this per tick."""
        plan = self.store.load(plan_id)
        if plan is None:
            raise PlanError("That run no longer exists.")
        if plan.status != RUNNING:
            return plan
        step = plan.next_step()
        if step is None:
            plan.status = FINISHED
            self.store.save(plan)
            self._record("task_finished", plan.goal,
                         detail="%d of %d steps" % (plan.done_count(), len(plan.steps)))
            self._emit("run_finished", plan)
            self.speak("Done, Sir. %d of %d steps." % (plan.done_count(), len(plan.steps)))
            return plan
        if step.status == WAITING:
            self._emit("needs_confirmation", plan, step, preview=self.preview(step))
            return plan
        if self._gated(step) and not getattr(step, "confirmed", False):
            if plan.autonomous and not self._always_asks(step):
                # He approved the plan, so this routine step runs. The way back is
                # written down before it does.
                step.confirmed = True
                self._record("task_autonomous", step.describe(), detail=plan.goal)
            else:
                step.status = WAITING
                plan.status = PAUSED
                self.store.save(plan)
                preview = self.preview(step)
                self._emit("needs_confirmation", plan, step, preview=preview)
                if self.on_confirm is None or not self.on_confirm(
                        {"plan_id": plan.plan_id, "step": step, "preview": preview}):
                    self._record("task_paused", plan.goal,
                                 detail="waiting: " + step.describe(), ok=False)
                    return plan
                step.confirmed = True
                plan.status = RUNNING
        from app.core import elevation

        if elevation.needs_admin(step.tool):
            try:
                elevation.request_step_elevation(step.describe(), self.elevation_confirm)
            except elevation.ElevationDeclined as declined:
                step.status = FAILED
                step.error = str(declined)
                plan.status = PAUSED
                self.store.save(plan)
                self._record("task_step_failed", step.describe(), detail=str(declined),
                             ok=False)
                self._emit("step_failed", plan, step, error=str(declined),
                           needs="This step needs administrator rights.")
                self.speak("I could not get the rights for step %d." % (step.index + 1))
                return plan
        step.status = RUNNING
        step.attempts += 1
        self.store.save(plan)
        self._note_undo(plan, step)
        self._emit("step_started", plan, step)
        self._record("task_step", step.describe(), detail=plan.goal)
        try:
            result, verified = self._run_step(step)
            if verified is False:
                raise StepVerificationFailed(
                    "The screen did not change after this step, so I did not mark it "
                    "done.")
            step.status = DONE
            step.result = str(result)[:2000]
            self.store.save(plan)
            self._emit("step_done", plan, step, verified=verified)
            return plan
        except Exception as error:                             # noqa: BLE001
            message = "%s: %s" % (type(error).__name__, error)
            self._record("task_step_retry", step.describe(), detail=message, ok=False)
            self._emit("step_retrying", plan, step, error=message)
            step.attempts += 1
            try:
                result, verified = self._run_step(step)
                if verified is False:
                    raise StepVerificationFailed(
                        "The screen still did not change after the retry.")
                step.status = DONE
                step.result = str(result)[:2000]
                self.store.save(plan)
                self._emit("step_done", plan, step, retried=True, verified=verified)
                return plan
            except Exception as second:                        # noqa: BLE001
                message = "%s: %s" % (type(second).__name__, second)
            put_back = self._roll_back(plan, step)
            step.status = FAILED
            step.error = message
            if put_back:
                step.note = (step.note + " " if step.note else "") + "Put back: " + put_back
            plan.status = PAUSED
            self.store.save(plan)
            self._record("task_step_failed", step.describe(), detail=message, ok=False)
            self._emit("step_failed", plan, step, error=message, put_back=put_back,
                       needs="NOVA stopped here. Fix this step or tell it to try again.")
            self.speak("Step %d failed. I have stopped." % (step.index + 1))
            return plan

    def cancel(self, plan_id: str) -> Plan:
        """Stop a run: the steps that had not run will not run.

        Cancelling is not a pause. A paused run waits for a decision; a cancelled one
        is over, and its remaining steps are marked so nothing can pick them up later.
        """
        plan = self.store.load(plan_id)
        if plan is None:
            raise PlanError("That run no longer exists.")
        for step in plan.steps:
            if step.status in (PENDING, RUNNING, WAITING):
                step.status = CANCELLED
        plan.status = CANCELLED
        self.store.save(plan)
        self._record("task_cancelled", plan.goal,
                     detail="stopped after %d of %d steps" % (plan.done_count(),
                                                               len(plan.steps)),
                     ok=False)
        self._emit("run_cancelled", plan)
        self.speak("Stopped, Sir.")
        return plan

    def approve(self, plan_id: str, index: int) -> Plan:
        """The user said yes to one gated step; continue the run."""
        plan = self.store.load(plan_id)
        if plan is None:
            raise PlanError("That run no longer exists.")
        for step in plan.steps:
            if step.index == index:
                step.confirmed = True
                if step.status == WAITING:
                    step.status = PENDING
        plan.status = RUNNING
        self.store.save(plan)
        self._record("task_approved", "step %d" % (index + 1), detail=plan.goal)
        return self.run(plan_id)

    def retry_step(self, plan_id: str, index: int) -> Plan:
        """Try a failed step again from where the run stopped."""
        plan = self.store.load(plan_id)
        if plan is None:
            raise PlanError("That run no longer exists.")
        for step in plan.steps:
            if step.index == index and step.status == FAILED:
                step.status = PENDING
                step.attempts = 0
                step.error = ""
        plan.status = RUNNING
        self.store.save(plan)
        return self.run(plan_id)

    def history(self, plan_id: str) -> list:
        """What NOVA did, step by step, for the 'What NOVA did' view."""
        plan = self.store.load(plan_id)
        if plan is None:
            return []
        lines = [{"step": step.index + 1, "tool": step.tool, "args": step.args,
                  "status": step.status, "result": step.result, "error": step.error,
                  "attempts": step.attempts} for step in plan.steps]
        return lines
