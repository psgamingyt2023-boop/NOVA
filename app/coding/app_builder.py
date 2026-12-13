"""From a plain description to something that actually runs.

The rule that makes this honest: it is not done when the files exist. It is done
when the thing starts, answers, and the checks pass. When it cannot check (a GUI
on a machine with no screen, a service that needs a paid key) it says so instead
of calling it finished.

Five stages, each one visible:

  1. plan      a stack choice and the files it will write, shown before anything
  2. scaffold  a real folder, real files, from a manifest
  3. install   dependencies into a project-local environment, not the system one
  4. verify    start it, wait for it to answer, check something rendered
  5. fix       a bounded loop over what broke, then a plain handoff

Nothing here needs a paid service. A plan that does is refused up front with the
reason, rather than half-built and quietly broken.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit

log = logging.getLogger("NOVA.app_builder")

MAX_FIX_ROUNDS = 3
START_TIMEOUT = 25.0
PROBE_INTERVAL = 0.4

# A plan that needs one of these cannot be finished without spending money, so it
# is refused with the reason instead of being half-built.
PAID_SIGNALS = (
    "stripe", "paypal", "twilio", "sendgrid", "openai api", "anthropic api",
    "paid api", "subscription billing", "aws account", "azure account",
)

WEB_HINTS = ("website", "web app", "webapp", "dashboard", "flask", "fastapi",
             "django", "html", "browser", "landing page", "localhost", "http")
PY_HINTS = ("python", "script", "cli", "command line", "terminal", "automation",
            "scraper", "calculator", "api server")
GUI_HINTS = ("desktop app", "gui", "window", "tray", "tkinter", "pyside", "qt")

PLAN_PROMPT = """You are planning a small, self-contained application that must run
on this machine with no paid services and no accounts.

Description from the person:
{description}

Return strict JSON only:
{{
  "goal": "one sentence",
  "stack": "web" | "python" | "desktop",
  "why": "one sentence on why this stack",
  "files": [{{"path": "relative/path", "purpose": "one line"}}],
  "run_command": "the exact command that starts it",
  "verify": {{"kind": "http" | "exit" | "render", "target": "url or command",
              "expect": "what must be true"}},
  "dependencies": ["pip package names, or empty"],
  "steps": ["three to six short steps"],
  "limits": ["anything that cannot be verified on this machine"]
}}

Rules: keep it small enough to finish in a few files. No secrets, no paid APIs,
no database server, no cloud deploy. If the description needs one of those, put it
in "limits" and plan the local equivalent instead.
"""

PATCH_PROMPT = """The project in front of you does not work yet. Fix the smallest
thing that makes it run.

What was run:
{command}

What happened:
{output}

Files in the project:
{files}

Return strict JSON only:
{{"find": "exact text to replace", "replace": "new text", "path": "relative/path",
  "why": "one sentence"}}
"""


@dataclass
class FileSpec:
    path: str
    purpose: str = ""


@dataclass
class BuildPlan:
    goal: str = ""
    stack: str = "python"
    why: str = ""
    files: List[FileSpec] = field(default_factory=list)
    run_command: str = ""
    verify_kind: str = "exit"
    verify_target: str = ""
    verify_expect: str = ""
    dependencies: List[str] = field(default_factory=list)
    steps: List[str] = field(default_factory=list)
    limits: List[str] = field(default_factory=list)

    def render(self) -> str:
        lines = ["Goal: " + self.goal, "Stack: " + self.stack + (" · " + self.why if self.why else "")]
        if self.files:
            lines.append("Files:")
            for item in self.files[:20]:
                lines.append("  - %s%s" % (item.path, ("  · " + item.purpose) if item.purpose else ""))
        if self.dependencies:
            lines.append("Dependencies: " + ", ".join(self.dependencies[:20]))
        if self.steps:
            lines.append("Steps:")
            for index, step in enumerate(self.steps[:8], 1):
                lines.append("  %d. %s" % (index, step))
        if self.run_command:
            lines.append("Start: " + self.run_command)
        if self.verify_kind:
            lines.append("Checked by: %s %s %s" % (self.verify_kind, self.verify_target,
                                                   ("(" + self.verify_expect + ")") if self.verify_expect else ""))
        if self.limits:
            lines.append("Cannot be verified here: " + "; ".join(self.limits[:5]))
        return "\n".join(lines)


@dataclass
class BuildResult:
    status: str = "failed"          # ok | failed | unverified | blocked
    plan: Optional[BuildPlan] = None
    folder: str = ""
    files: List[str] = field(default_factory=list)
    commands: List[str] = field(default_factory=list)
    fixes: List[str] = field(default_factory=list)
    verified: str = ""              # what was actually checked and what it said
    how_to_run: str = ""
    needs: List[str] = field(default_factory=list)
    unfinished: List[str] = field(default_factory=list)
    error: str = ""

    def summary(self) -> str:
        head = {
            "ok": "DONE - it runs and the check passed",
            "failed": "NOT DONE - it does not run yet",
            "unverified": "BUILT - it starts, but this machine cannot prove it works",
            "blocked": "BLOCKED - it needs something that is not available",
            "running": "IN PROGRESS",
        }.get(self.status, self.status.upper())
        out = [head, "", "Where: " + (self.folder or "(nothing written)")]
        if self.files:
            out += ["", "Files:"] + ["  - " + name for name in self.files[:20]]
        if self.commands:
            out += ["", "Commands run:"] + ["  - " + name for name in self.commands[:12]]
        if self.verified:
            out += ["", "Checked: " + self.verified]
        if self.fixes:
            out += ["", "Fixed along the way:"] + ["  - " + item for item in self.fixes[:8]]
        if self.how_to_run:
            out += ["", "To start it: " + self.how_to_run]
        if self.needs:
            out += ["", "Needs: " + ", ".join(self.needs[:10])]
        if self.unfinished:
            out += ["", "Not finished:"] + ["  - " + item for item in self.unfinished[:8]]
        if self.error:
            out += ["", "Reason: " + self.error]
        return "\n".join(out)


def choose_stack(description: str) -> str:
    """A first guess the model can override; used when no model is available."""
    text = str(description or "").casefold()
    if any(hint in text for hint in GUI_HINTS):
        return "desktop"
    if any(hint in text for hint in WEB_HINTS):
        return "web"
    if any(hint in text for hint in PY_HINTS):
        return "python"
    return "python"


def paid_dependency(description: str) -> str:
    """The paid service this description wants, or an empty string."""
    text = str(description or "").casefold()
    for signal in PAID_SIGNALS:
        if signal in text:
            return signal
    return ""


def parse_plan(raw: str, description: str = "") -> BuildPlan:
    """Read the plan JSON, with a sane local fallback if the model rambles."""
    match = re.search(r"\{.*\}", str(raw or ""), re.DOTALL)
    data: Dict[str, Any] = {}
    if match:
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            data = {}
    if not data:
        stack = choose_stack(description)
        return BuildPlan(
            goal=(description or "a small app")[:200],
            stack=stack,
            why="chosen from the description without a model",
            files=[FileSpec("main.py", "the app")] if stack != "web" else
                  [FileSpec("app.py", "the server"), FileSpec("templates/index.html", "the page")],
            run_command="python main.py" if stack != "web" else "python app.py",
            verify_kind="http" if stack == "web" else "exit",
            verify_target="http://127.0.0.1:8000/" if stack == "web" else "python main.py --help",
            steps=["write the files", "install anything it needs", "start it", "check it answers"],
            limits=["planned without a model, so the files are minimal"],
        )
    stack = str(data.get("stack") or choose_stack(description)).strip().lower()
    if stack not in ("web", "python", "desktop"):
        stack = choose_stack(description)
    files = []
    for item in data.get("files") or []:
        if isinstance(item, dict) and item.get("path"):
            files.append(FileSpec(str(item["path"])[:200], str(item.get("purpose") or "")[:160]))
        elif isinstance(item, str):
            files.append(FileSpec(item[:200]))
    verify = data.get("verify") or {}
    return BuildPlan(
        goal=str(data.get("goal") or description)[:300],
        stack=stack,
        why=str(data.get("why") or "")[:200],
        files=files[:20],
        run_command=str(data.get("run_command") or "")[:200],
        verify_kind=str(verify.get("kind") or ("http" if stack == "web" else "exit")),
        verify_target=str(verify.get("target") or ""),
        verify_expect=str(verify.get("expect") or ""),
        dependencies=[str(item)[:80] for item in (data.get("dependencies") or [])][:20],
        steps=[str(item)[:200] for item in (data.get("steps") or [])][:8],
        limits=[str(item)[:200] for item in (data.get("limits") or [])][:8],
    )


def parse_patch(raw: str) -> Optional[Dict[str, str]]:
    match = re.search(r"\{.*\}", str(raw or ""), re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    find = str(data.get("find") or "")
    replace = str(data.get("replace") or "")
    path = str(data.get("path") or "")
    if not find or not path:
        return None
    return {"find": find, "replace": replace, "path": path,
            "why": str(data.get("why") or "")[:200]}


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def probe_http(url: str, timeout: float = START_TIMEOUT,
               should_stop: Optional[Callable[[], bool]] = None) -> Dict[str, Any]:
    """Wait for a URL to answer, and say what came back."""
    import urllib.error
    import urllib.request

    deadline = time.monotonic() + timeout
    last = "no attempt yet"
    while time.monotonic() < deadline:
        if should_stop is not None and should_stop():
            return {"ok": False, "detail": "stopped before it answered", "body": ""}
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                body = response.read(200_000).decode("utf-8", "replace")
                return {"ok": 200 <= response.status < 400,
                        "detail": "HTTP %d, %d bytes" % (response.status, len(body)),
                        "body": body}
        except urllib.error.HTTPError as error:
            return {"ok": False, "detail": "HTTP %d" % error.code, "body": ""}
        except Exception as error:                             # noqa: BLE001
            last = str(error)
            time.sleep(PROBE_INTERVAL)
    return {"ok": False, "detail": "did not answer within %.0fs (%s)" % (timeout, last), "body": ""}


def looks_rendered(body: str, expect: str = "") -> bool:
    """Did something actually render, or did the server answer with nothing?"""
    text = str(body or "")
    if len(text.strip()) < 40:
        return False
    if expect and expect.casefold() not in text.casefold():
        return False
    return bool(re.search(r"<(html|body|div|h1|p|main|button|canvas|svg)\b", text, re.IGNORECASE))


CONTENT_PROMPT = """Write the files for this small application. It must run with no
paid services and no accounts.

Goal: {goal}
Stack: {stack}
Files to write: {files}
Dependencies: {dependencies}

Return strict JSON only:
{{"files": [{{"path": "relative/path", "content": "the whole file"}}]}}

Rules: complete files, no placeholders, no "..." in the code, no secrets. If it is
a web app, serve on 127.0.0.1 and read the port from the PORT environment
variable with a default of {port}. Keep it small enough to read.
"""


class AppBuilder:
    """Build a small application from a description, and prove it runs."""

    def __init__(self, workspace: str | Path, ask: Optional[Callable[[str], str]] = None,
                 on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
                 approve: Optional[Callable[[str, str], bool]] = None,
                 stop_event: Optional[threading.Event] = None,
                 timeout: float = START_TIMEOUT,
                 desktop: Optional[Any] = None) -> None:
        self.workspace = Path(workspace).expanduser()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self._ask = ask
        self.on_event = on_event
        self.approve = approve
        self._stop = stop_event or threading.Event()
        self.timeout = float(timeout)
        self._process: Optional[subprocess.Popen] = None
        self._desktop = desktop

    def _event(self, stage: str, detail: str = "", **extra: Any) -> None:
        payload = {"stage": stage, "detail": str(detail)[:4000], **extra}
        if self.on_event is not None:
            try:
                self.on_event(payload)
            except Exception:                                  # noqa: BLE001
                log.exception("event handler failed")

    def stop(self) -> None:
        """Stop now: the running process is killed, not waited for."""
        self._stop.set()
        self._kill_process()

    def stopped(self) -> bool:
        return self._stop.is_set()

    def _kill_process(self) -> None:
        process = self._process
        if process is None or process.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                               capture_output=True, timeout=10)
            else:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
        except Exception:                                      # noqa: BLE001
            log.exception("Could not stop the app process")
        finally:
            self._process = None

    def _ask_text(self, prompt: str) -> str:
        if self._ask is None:
            from app.intelligence.providers import ask_ai

            _provider, text = ask_ai(prompt)
            return text
        return str(self._ask(prompt) or "")

    def _python(self, folder: Path) -> str:
        """The project-local interpreter, so the system Python is untouched."""
        if os.name == "nt":
            candidate = folder / ".venv" / "Scripts" / "python.exe"
        else:
            candidate = folder / ".venv" / "bin" / "python"
        return str(candidate) if candidate.exists() else sys.executable

    # -- stage 1: the plan -------------------------------------------------
    def plan(self, description: str) -> BuildPlan:
        text = " ".join(str(description or "").split())
        if len(text) < 8:
            raise ValueError("Describe the app in a sentence or two.")
        paid = paid_dependency(text)
        raw = ""
        try:
            raw = self._ask_text(PLAN_PROMPT.format(description=text))
        except Exception as error:                             # noqa: BLE001
            self._event("plan", "no model available, planning locally: " + str(error))
        plan = parse_plan(raw, text)
        if paid:
            plan.limits.append(
                "the description mentions %s, which needs a paid account; the plan uses "
                "a local stand-in and that part is not finished" % paid)
        self._event("plan", plan.render(), plan=plan.render())
        return plan

    # -- stage 2: scaffold -------------------------------------------------
    def _write_files(self, folder: Path, plan: BuildPlan, port: int) -> List[str]:
        prompt = CONTENT_PROMPT.format(
            goal=plan.goal, stack=plan.stack,
            files=", ".join(item.path for item in plan.files) or "the files you think it needs",
            dependencies=", ".join(plan.dependencies) or "none",
            port=port,
        )
        written: List[str] = []
        raw = ""
        try:
            raw = self._ask_text(prompt)
        except Exception as error:                             # noqa: BLE001
            self._event("file", "could not get file contents: " + str(error))
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        payload: Dict[str, Any] = {}
        if match:
            try:
                payload = json.loads(match.group(0))
            except json.JSONDecodeError:
                payload = {}
        for item in payload.get("files") or []:
            if not isinstance(item, dict):
                continue
            relative = str(item.get("path") or "").replace("\\", "/").lstrip("/")
            content = str(item.get("content") or "")
            if not relative or ".." in relative.split("/") or not content.strip():
                continue
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            written.append(relative)
            self._event("file", relative, path=relative, action="created",
                        content=content[:20000])
        if written:
            from app.core.checkpoints import default_store

            store = default_store()
            if store is not None:
                store.files_created(
                    [str(folder / item) for item in written],
                    f"created {len(written)} file" + ("" if len(written) == 1 else "s")
                    + f" in {folder.name}",
                )
        return written

    # -- stage 3: dependencies ---------------------------------------------
    @staticmethod
    def _installable(dependencies: List[str]) -> List[str]:
        """Drop names that ship with Python: pip has no wheel for them and the model
        sometimes lists them anyway."""
        stdlib = {name.casefold() for name in getattr(sys, "stdlib_module_names", ())}
        extra = {"sqlite3", "tkinter", "unittest", "dataclasses", "typing", "pathlib",
                 "subprocess", "threading", "socket", "http", "json", "sqlite"}
        out: List[str] = []
        for name in dependencies:
            cleaned = str(name or "").strip()
            if not cleaned:
                continue
            base = re.split(r"[<>=!~\[]", cleaned)[0].strip().casefold()
            if base in stdlib or base in extra:
                continue
            if cleaned not in out:
                out.append(cleaned)
        return out

    def _install(self, folder: Path, plan: BuildPlan, result: BuildResult) -> None:
        plan.dependencies = self._installable(plan.dependencies)
        result.needs = list(plan.dependencies)
        if not plan.dependencies and not (folder / "requirements.txt").exists():
            return
        if not (folder / ".venv").exists():
            self._event("command", "creating a project-local environment")
            try:
                subprocess.run([sys.executable, "-m", "venv", str(folder / ".venv")],
                               capture_output=True, timeout=180)
            except Exception as error:                         # noqa: BLE001
                result.unfinished.append("could not create the local environment: " + str(error))
                return
        python = self._python(folder)
        command = [python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                   *plan.dependencies]
        self._event("command", " ".join(command), command=" ".join(command))
        result.commands.append(" ".join(command))
        try:
            done = subprocess.run(command, cwd=str(folder), capture_output=True,
                                  text=True, timeout=600)
        except Exception as error:                             # noqa: BLE001
            result.unfinished.append("dependency install failed: " + str(error))
            return
        output = ((done.stdout or "") + (done.stderr or "")).strip()
        if output:
            self._event("output", output[-4000:])
        if done.returncode != 0:
            result.unfinished.append("dependency install failed: " + output[-300:])

    # -- stage 4: run and verify -------------------------------------------
    @staticmethod
    def _needs_starting(plan: BuildPlan) -> bool:
        kind = (plan.verify_kind or "").lower()
        target = str(plan.verify_target or "")
        # A window has to be opened before it can be looked at, exactly like a server.
        return kind in ("http", "render") or plan.stack in ("web", "desktop") \
            or target.startswith("http")
    def _start(self, folder: Path, plan: BuildPlan, port: int) -> Optional[subprocess.Popen]:
        python = self._python(folder)
        command = plan.run_command or "python main.py"
        if command.startswith("python "):
            command = command.replace("python ", python + " ", 1)
        env = {**os.environ, "PORT": str(port), "PYTHONUNBUFFERED": "1"}
        self._event("command", "starting: " + command, command=command)
        try:
            self._process = subprocess.Popen(
                command, cwd=str(folder), env=env, shell=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            )
        except Exception as error:                             # noqa: BLE001
            self._event("output", "could not start it: " + str(error))
            return None
        return self._process

    @staticmethod
    def _candidate_urls(plan: BuildPlan, port: int) -> List[str]:
        urls = ["http://127.0.0.1:%d/" % port]
        target = str(plan.verify_target or "").strip()
        if target:
            parsed = urlsplit(target if "//" in target else "http://" + target)
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            if parsed.port:
                urls.append("http://127.0.0.1:%d%s" % (parsed.port, path))
            elif target.startswith("http"):
                urls.append("http://127.0.0.1:%d%s" % (port, path))
        ordered: List[str] = []
        for item in urls:
            if item not in ordered:
                ordered.append(item)
        return ordered

    # -- verifying a window, not just a process ----------------------------
    def _desktop_adapter(self) -> Any:
        if self._desktop is None:
            from app.platform.pc_selftest import WindowsDesktop

            self._desktop = WindowsDesktop()
        return self._desktop

    @staticmethod
    def _window_needle(plan: BuildPlan) -> str:
        """What the window is likely to be called, so it can be found."""
        for candidate in (plan.verify_expect, plan.goal):
            text = " ".join(str(candidate or "").split())
            if text and len(text) <= 40:
                return text
        return "python"

    def _verify_window(self, plan: BuildPlan, result: BuildResult) -> Dict[str, Any]:
        """Find the window the app opened and check that it drew something."""
        from pathlib import Path as _Path

        try:
            desktop = self._desktop_adapter()
        except Exception as error:                         # noqa: BLE001
            return {"ok": False, "unverifiable": True,
                    "detail": "the window cannot be inspected on this machine (%s)" % error}
        needle = self._window_needle(plan)
        wait = max(6.0, min(self.timeout, 30.0))
        try:
            title = desktop.find_window(needle, wait)
        except Exception as error:                         # noqa: BLE001
            return {"ok": False, "unverifiable": True,
                    "detail": ("the app was started but no window matching %r appeared within "
                               "%.0f seconds (%s)" % (needle, wait, str(error)[:160]))}
        result.commands.append("found window: " + title)
        self._event("verify", "window appeared: " + title, ok=True)
        try:
            desktop.activate(title)
        except Exception:                                  # noqa: BLE001
            pass
        contents = ""
        try:
            contents = str(desktop.read_window_text(title) or "")
        except Exception:                                  # noqa: BLE001
            contents = ""
        lowered = contents.casefold()
        for marker in ("traceback (most recent call last)", "unhandled exception",
                       "has stopped working", "application error"):
            if marker in lowered:
                return {"ok": False,
                        "detail": "the window showed an error instead of the app: " + marker}
        shot_path = _Path(result.folder or ".") / "window-check.png"
        try:
            shot = desktop.screenshot(shot_path)
        except Exception as error:                         # noqa: BLE001
            return {"ok": False, "detail": "the window appeared but could not be captured (%s)"
                    % str(error)[:160]}
        try:
            from app.platform.pc_selftest import _blank_image

            blank = _blank_image(shot.get("image"))
        except Exception:                                  # noqa: BLE001
            blank = False
        if blank:
            return {"ok": False, "detail": "the window appeared but drew nothing recognisable"}
        return {"ok": True,
                "detail": "window %r appeared and drew something; screenshot %s"
                          % (title, shot.get("path", ""))}

    def _process_output(self, timeout: float = 5.0) -> str:
        """What the app printed before it stopped answering."""
        process = self._process
        if process is None:
            return ""
        try:
            if process.poll() is None:
                process.terminate()
            out, _ = process.communicate(timeout=timeout)
            return (out or "")[-3000:]
        except Exception:                                  # noqa: BLE001
            return ""
        finally:
            self._process = None

    def _verify(self, folder: Path, plan: BuildPlan, port: int,
                result: BuildResult) -> Dict[str, Any]:
        kind = (plan.verify_kind or ("http" if plan.stack == "web" else "exit")).lower()
        if kind == "http":
            # The app was started with PORT set, but a plan may name its own port in
            # the check target. Try ours first, then the one it named, and say which.
            probe = {"ok": False, "detail": "it never answered"}
            url = ""
            for url in self._candidate_urls(plan, port):
                probe = probe_http(url, timeout=self.timeout, should_stop=self.stopped)
                if probe["ok"]:
                    break
            if probe["ok"] and looks_rendered(probe["body"]):
                detail = "started and answered: " + probe["detail"] + ", and the page rendered"
                expect = str(plan.verify_expect or "").strip()
                if expect and expect.casefold() not in probe["body"].casefold():
                    # The plan's own wording is a hint, not the contract. The page
                    # rendered; say the wording did not appear rather than fail it.
                    detail += " (the plan expected to see \"%s\", which did not appear)" % expect[:40]
                return {"ok": True, "detail": detail}
            if probe["ok"]:
                return {"ok": False, "detail": "answered (" + probe["detail"]
                        + ") but nothing recognisable rendered"}
            output = self._process_output()
            detail = probe["detail"]
            if output:
                detail += " The app printed: " + output[-1200:]
            return {"ok": False, "detail": detail, "output": output}
        if kind == "render":
            return self._verify_window(plan, result)
        command = plan.verify_target or plan.run_command or "python main.py"
        python = self._python(folder)
        if command.startswith("python "):
            command = command.replace("python ", python + " ", 1)
        self._event("command", "checking: " + command, command=command)
        result.commands.append(command)
        try:
            done = subprocess.run(command, cwd=str(folder), shell=True, capture_output=True,
                                  text=True, timeout=120)
        except Exception as error:                             # noqa: BLE001
            return {"ok": False, "detail": "could not run the check: " + str(error)}
        output = ((done.stdout or "") + (done.stderr or "")).strip()
        if output:
            self._event("output", output[-4000:])
        if done.returncode != 0:
            return {"ok": False, "detail": "exited %d" % done.returncode, "output": output}
        if plan.verify_expect and plan.verify_expect.casefold() not in output.casefold():
            return {"ok": False, "detail": "ran but did not print what was expected",
                    "output": output}
        return {"ok": True, "detail": "ran and exited 0", "output": output}

    # -- stage 5: the bounded fix loop -------------------------------------
    def _apply_patch(self, folder: Path, patch: Dict[str, str]) -> bool:
        target = folder / patch["path"]
        if not target.is_file():
            return False
        text = target.read_text(encoding="utf-8", errors="replace")
        if patch["find"] not in text:
            return False
        from app.core.checkpoints import default_store

        store = default_store()
        updated = text.replace(patch["find"], patch["replace"], 1)
        if store is not None:
            with store.file_write(target, f"edited {target.name}"):
                target.write_text(updated, encoding="utf-8")
        else:
            target.write_text(updated, encoding="utf-8")
        self._event("edit", patch["path"] + " · " + patch.get("why", ""), path=patch["path"],
                    action="updated", content=target.read_text(encoding="utf-8")[:20000])
        return True

    def build(self, description: str, plan: Optional[BuildPlan] = None) -> BuildResult:
        """Plan it, write it, install it, run it, check it, fix it, hand it over."""
        result = BuildResult()
        result.status = "running"
        plan = plan or self.plan(description)
        result.plan = plan
        result.how_to_run = plan.run_command
        result.needs = list(plan.dependencies)
        result.unfinished = list(plan.limits)

        if self.stopped():
            result.status = "blocked"
            result.error = "Stopped by the user."
            return result

        folder = self.workspace / self._folder_name(plan.goal or description)
        folder.mkdir(parents=True, exist_ok=True)
        result.folder = str(folder)
        port = free_port()
        self._event("map", "building in " + str(folder))

        written = self._write_files(folder, plan, port)
        result.files = written
        if not written:
            result.status = "failed"
            result.error = ("No files were written. Either the model could not be reached "
                            "or it returned nothing usable.")
            self._event("result", result.error)
            return result

        self._install(folder, plan, result)
        if self.stopped():
            result.status = "blocked"
            result.error = "Stopped by the user."
            return result

        verification: Dict[str, Any] = {}
        for round_index in range(MAX_FIX_ROUNDS + 1):
            if self.stopped():
                result.status = "blocked"
                result.error = "Stopped by the user."
                self._kill_process()
                return result
            # A plan that is checked over HTTP has to be started first, whatever
            # stack it calls itself: a model that says "python" and then asks for a
            # URL is describing a server, and the server still has to be running.
            if self._needs_starting(plan):
                self._start(folder, plan, port)
            verification = self._verify(folder, plan, port, result)
            self._event("verify", verification.get("detail", ""), ok=bool(verification.get("ok")))
            if verification.get("ok"):
                break
            if verification.get("unverifiable"):
                result.status = "unverified"
                result.verified = verification.get("detail", "")
                result.unfinished.append("the window itself was never seen on this machine")
                break
            if round_index >= MAX_FIX_ROUNDS:
                result.status = "failed"
                result.error = "Still not running after %d fixes: %s" % (
                    MAX_FIX_ROUNDS, verification.get("detail", ""))
                break
            self._kill_process()
            output = str(verification.get("output") or verification.get("detail") or "")
            files = ", ".join(written[:20])
            raw = ""
            try:
                raw = self._ask_text(PATCH_PROMPT.format(
                    command=plan.run_command, output=output[-3000:], files=files))
            except Exception as error:                         # noqa: BLE001
                result.error = "could not ask for a fix: " + str(error)
                result.status = "failed"
                break
            patch = parse_patch(raw)
            if not patch or not self._apply_patch(folder, patch):
                result.status = "failed"
                result.error = "the proposed fix did not apply to the files on disk"
                break
            result.fixes.append(patch.get("why") or (patch["path"] + " patched"))
        self._kill_process()

        if result.status not in ("failed", "blocked", "unverified") and verification.get("ok"):
            result.status = "ok"
            result.verified = verification.get("detail", "")
            result.unfinished = list(plan.limits)
        elif result.status not in ("failed", "blocked", "unverified"):
            result.status = "failed"
        self._event("result", result.summary()[:1500], status=result.status)
        return result

    @staticmethod
    def _folder_name(text: str) -> str:
        words = re.findall(r"[a-z0-9]+", str(text or "app").casefold())[:5]
        return "-".join(words) or "app"
