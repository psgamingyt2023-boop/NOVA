#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NOVA CODING HARNESS - one file, standard library only.
======================================================

A coding agent loop that maps the repo, plans, edits surgically, validates every
edit at the edit, runs the project's real tests, reads the failures, iterates,
and refuses to say "done" unless verification actually passed.

USAGE - from code (drop-in, same discipline as the Nova core)
-------------------------------------------------------------
    from nova_coding import NOVACoder

    coder = NOVACoder(repo="C:/Users/me/projects/NOVA")   # or omit -> cwd
    result = coder.run("Fix the failing test in tests/test_cart.py")

    print(result.status)        # ok | failed | blocked | unverified
    print(result.text)          # change summary, honest about tests
    for event in result.events: # progress stream, feed straight to your UI
        print(event["stage"], event.get("detail", ""))

With a progress callback and a human approval hook:

    def on_event(ev): ui.log(ev.get("detail", ev["stage"]))
    def approve(action, detail): return ui.ask_yes_no(f"{action}: {detail}")

    coder = NOVACoder(repo=".", on_event=on_event, approve=approve)
    result = coder.run("Add input validation to the checkout endpoint")

USAGE - from the command line
-----------------------------
    python nova_coding.py --repo . "Fix the failing test in tests/test_cart.py"
    python nova_coding.py --repo . --plan-only "Refactor the auth module"
    python nova_coding.py --selftest          # offline end-to-end proof, no API key
    python nova_coding.py --doctor            # what toolchain it can see here

CONFIG
------
Everything tunable lives in the Config dataclass directly below. The default is
Groq's free plan (openai/gpt-oss-120b over its OpenAI-compatible endpoint) and the
key comes from GROQ_API_KEY. Any OpenAI-compatible endpoint works instead:
--base-url plus --api-key-env, for example Gemini's compat endpoint, OpenRouter,
or a paid OpenAI key. No Ollama, no local runtime, nothing to install.

DESIGN RULES THIS FILE HOLDS ITSELF TO
--------------------------------------
1. Never edit blind. The repo is mapped before the first edit, and the map is
   in the model's context for every turn.
2. Surgical edits only. Exact-match search/replace with a uniqueness check.
   Whole-file writes are allowed only for files that do not exist yet.
3. Validation at the edit, not at the end. Python via ast.parse, JSON via
   json.loads, JS/TS via node --check when node exists, C/C++ via the compiler
   when one exists, and a delimiter-balance check as the floor for everything
   else. A broken edit is rejected and reverted immediately.
4. Real commands only. Test and build commands are discovered from the project
   (pyproject/tox/setup.cfg/package.json/Cargo.toml/CMakeLists/Makefile), never
   invented.
5. Bounded loop with escalation. Repeated identical failures change strategy
   instead of spinning, and then stop and report honestly.
6. No success without verification. If the tests fail, status is "failed" and
   the output is in the report. If no test command exists, status is
   "unverified" - never "ok".
7. Reversible. Git checkpoint before the first edit, plus an on-disk patch
   snapshot. One call to undo.
8. No third-party dependency. urllib for HTTP, subprocess for tools, ast for
   Python. If node/clang/git are missing, the harness degrades and says so.

WHAT THIS CANNOT DO
-------------------
It does not make a model smarter. It removes the ways a decent model wastes its
own capability: editing without context, rewriting whole files, breaking syntax
silently, inventing test commands, spinning on the same error, and claiming
success it never checked. A weak model in this harness still writes weak code -
it just fails loudly instead of quietly.
"""

from __future__ import annotations

import argparse
import ast
import dataclasses
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from app.coding.code_graph import build_graph, names_in
from app.coding.failure_memory import FailureMemory
from app.coding.self_review import review_diff
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple


# ===========================================================================
# 1. CONFIG - everything tunable, in one place
# ===========================================================================

@dataclass
class Config:
    # ---- model -----------------------------------------------------------
    provider: str = "openai"                 # openai-compatible | anthropic | scripted
    model: str = "openai/gpt-oss-120b"       # Groq free plan; strongest free coding model there
    api_key_env: str = "GROQ_API_KEY"
    base_url: str = "https://api.groq.com/openai/v1"
    api_style: str = "chat"                  # chat | responses  (OpenAI tool calling)
    escalate_model: str = ""                 # optional stronger model used after stagnation
    escalate_after: int = 3                  # identical failures before escalating
    max_tokens: int = 4000
    temperature: float = 0.2
    request_timeout: int = 180
    retries: int = 2

    # ---- live streaming ---------------------------------------------------
    # Both callbacks receive what the model is producing right now. They are
    # the only source of the live view: when a model is slow, the view is slow.
    # A project's scripts get a scrubbed environment. Anything a script genuinely
    # needs must be named here, one variable at a time, by the user.
    allow_env: Tuple[str, ...] = ()
    # Project scripts run with outbound HTTP pointed at a dead port by default.
    offline_scripts: bool = True

    on_delta: Optional[Callable[[str], None]] = None          # assistant text
    on_tool_delta: Optional[Callable[[str, int, bool], None]] = None  # (fragment, call index, first fragment of that call)

    # ---- loop ------------------------------------------------------------
    max_steps: int = 40                      # hard ceiling on model turns
    max_edits: int = 60                      # hard ceiling on file mutations
    max_test_runs: int = 12                  # hard ceiling on verification runs
    # Edits applied before the suite runs. A change that spans files is one
    # operation, not a ping-pong of unrelated edits, so the burst is verified
    # together. 1 restores a test run after every single edit.
    test_batch: int = 3
    max_context_chars: int = 90_000          # prompt budget for the repo map
    max_file_read_chars: int = 24_000        # one read_file call
    max_repo_files: int = 4000               # walk ceiling
    test_timeout: int = 300                  # seconds per command
    tool_mode: str = "auto"                  # auto | native | json

    # ---- safety ----------------------------------------------------------
    allow_network: bool = False              # may the model run curl/pip install
    allow_shell: bool = True                 # may run non-test shell commands at all
    require_approval: str = "writes"         # never | writes | always
    max_write_bytes: int = 400_000           # refuse giant single writes
    protected_names: Tuple[str, ...] = (
        ".git", "node_modules", ".venv", "venv", "__pycache__", ".next",
        "dist", "build", ".nova_coding", ".env", "package-lock.json",
        "pnpm-lock.yaml", "yarn.lock", "poetry.lock",
    )
    protected_suffixes: Tuple[str, ...] = (
        ".lock", ".pem", ".key", ".pfx", ".keystore", ".sqlite", ".db",
    )

    # ---- behaviour -------------------------------------------------------
    checkpoint: bool = True                  # git checkpoint before first edit
    write_checkpoint_dir: str = ".nova_coding/checkpoints"
    verify_before_edit: bool = True          # run tests once to see the baseline
    require_read_before_edit: bool = True    # refuse edits to files never read this run
    work_roots: Tuple[str, ...] = ()         # empty = this repo only; nothing else is writable
    allow_dependency_install: bool = True    # install from the project's own manifest
    dependency_timeout: int = 900
    stop_on_green: bool = True               # stop as soon as tests pass
    verbose: bool = False

    def key(self) -> str:
        return os.environ.get(self.api_key_env, "").strip()


# ===========================================================================
# 2. RESULTS AND ERRORS
# ===========================================================================

class HarnessError(Exception):
    """A failure the harness itself owns (bad repo, refused action, no model)."""


class EditRejected(HarnessError):
    """An edit that would have broken the file, refused before it landed."""


class ModelUnavailable(HarnessError):
    """No key, no endpoint, no model - the run cannot start without a human."""


@dataclass
class Change:
    path: str
    action: str                     # created | updated | deleted
    added: int = 0
    removed: int = 0
    backup: str = ""

    def line(self) -> str:
        sign = {"created": "+", "updated": "~", "deleted": "-"}.get(self.action, "?")
        return f"{sign} {self.path}  (+{self.added}/-{self.removed})"


@dataclass
class CommandResult:
    command: str
    exit_code: int
    output: str
    duration: float
    ok: bool = False
    timed_out: bool = False

    def tail(self, n: int = 40) -> str:
        lines = self.output.rstrip().splitlines()
        return "\n".join(lines[-n:])


@dataclass
class Failure:
    test: str = ""
    path: str = ""
    line: int = 0
    message: str = ""

    def signature(self) -> str:
        """Stable-ish identity used to detect the same failure repeating."""
        core = re.sub(r"\d+", "#", f"{self.test} {self.message}")[:300]
        return hashlib.sha1(core.encode("utf-8", "replace")).hexdigest()[:12]

    def render(self) -> str:
        loc = f"{self.path}:{self.line}" if self.path else ""
        bits = [b for b in (self.test, loc, self.message) if b]
        return " | ".join(bits)


@dataclass
class TestReport:
    command: str = ""
    ran: bool = False
    ok: bool = False
    exit_code: int = 0
    duration: float = 0.0
    output: str = ""
    failures: List[Failure] = field(default_factory=list)

    def tail(self, n: int = 40) -> str:
        lines = (self.output or "").rstrip().splitlines()
        return "\n".join(lines[-n:])

    @property
    def signatures(self) -> Tuple[str, ...]:
        sigs = tuple(sorted({f.signature() for f in self.failures}))
        if sigs:
            return sigs
        return () if self.ok else ("<exit:%d>" % self.exit_code,)


@dataclass
class Plan:
    goal: str = ""
    steps: List[str] = field(default_factory=list)
    files: List[str] = field(default_factory=list)
    risk: str = "reversible"
    # What the change reaches beyond the edited line, from the code graph.
    impact: str = ""
    # What the tests are expected to say afterwards, in plain words.
    expected: str = ""

    def render(self) -> str:
        out = [f"Goal: {self.goal}"]
        for i, s in enumerate(self.steps, 1):
            out.append(f"  {i}. {s}")
        if self.files:
            out.append("Files: " + ", ".join(self.files))
        if self.impact:
            out.append("")
            out.append(self.impact)
        if self.expected:
            out.append("")
            out.append("Expected after the change: " + self.expected)
        return "\n".join(out)


@dataclass
class CodingResult:
    """What the caller gets back. Mirrors the Nova BrainResult shape."""
    status: str = "failed"          # ok | failed | blocked | unverified
    text: str = ""
    events: List[Dict[str, Any]] = field(default_factory=list)
    error: str = ""
    steps: int = 0
    changes: List[Change] = field(default_factory=list)
    tests_before: Optional[TestReport] = None
    tests_after: Optional[TestReport] = None
    plan: Optional[Plan] = None
    checkpoint: str = ""
    duration: float = 0.0
    review: Any = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def diffstat(self) -> str:
        if not self.changes:
            return "no files changed"
        return "\n".join(c.line() for c in self.changes)

    def summary(self) -> str:
        head = {
            "ok": "DONE - verified by the test suite",
            "failed": "NOT DONE - verification failed",
            "blocked": "BLOCKED - needs a human decision",
            "unverified": "CHANGES MADE - not verified (no test command found)",
        }.get(self.status, self.status.upper())
        out = [head, "", f"Task: {self.plan.goal if self.plan else ''}", "",
               f"Steps: {self.steps}   Edits: {len(self.changes)}   Time: {self.duration:.1f}s",
               "", "Changes:", self.diffstat()]
        if self.tests_after and self.tests_after.ran:
            t = self.tests_after
            out += ["", f"Tests: {t.command}",
                    f"  exit {t.exit_code} in {t.duration:.1f}s - "
                    + ("PASS" if t.ok else f"{len(t.failures)} failure(s)")]
            if not t.ok:
                out += ["", "Failing:", *[f"  - {f.render()}" for f in t.failures[:8]],
                        "", "Last output:", t.tail(30)]
        elif self.tests_before and not self.tests_before.ran:
            out += ["", "Tests: no test command could be discovered in this project."]
        if self.review is not None and getattr(self.review, "findings", None):
            out += ["", self.review.render()]
        if self.error:
            out += ["", f"Reason: {self.error}"]
        if self.checkpoint:
            out += ["", f"Undo: NOVACoder(repo=...).restore({self.checkpoint!r})"]
        return "\n".join(out)

    def as_brain_result(self) -> Dict[str, Any]:
        """Shape-compatible with NOVA's BrainResult for a one-line swap."""
        return {
            "status": "ok" if self.status == "ok" else "failed",
            "text": self.summary(),
            "conversation_id": "coding",
            "pending_approvals": (),
            "events": tuple(self.events),
            "error": self.error,
        }


# ===========================================================================
# 3. PATHS AND SAFETY - the jail every write goes through
# ===========================================================================

def norm_rel(path: str) -> str:
    """Normalise a model-supplied relative path; refuse anything that escapes."""
    raw = (path or "").strip().replace("\\", "/")
    raw = re.sub(r"^\./+", "", raw)
    if not raw:
        raise HarnessError("Empty path.")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise HarnessError(f"Absolute paths are not allowed: {path!r}")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise HarnessError(f"Path escapes the repo: {path!r}")
    return "/".join(parts)


def within(root: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(root.resolve())
        return True
    except Exception:                                        # noqa: BLE001
        return False


def is_protected(rel: str, cfg: Config) -> bool:
    parts = rel.split("/")
    if any(p in cfg.protected_names for p in parts):
        return True
    low = rel.lower()
    if any(low.endswith(s) for s in cfg.protected_suffixes):
        return True
    if parts and parts[-1].startswith(".env"):
        return True
    return False


def safety():
    """NOVA's hard floor when it is importable, else this module's own copy."""
    try:
        from app.platform import safety_policy as policy
        return policy
    except Exception:                                        # noqa: BLE001 - standalone use
        return _FALLBACK_POLICY


PROTECTED_DIR_NAMES = frozenset({
    "windows", "system32", "syswow64", "winsxs", "boot", "efi", "drivers",
    "program files", "program files (x86)", "programdata", "system volume information",
    "$recycle.bin", "recovery", "usr", "bin", "sbin", "etc",
})
PROTECTED_SUFFIXES = (".sys", ".drv", ".efi", ".mui", ".cat", ".inf")


class _Verdict:
    __slots__ = ("action", "reason")

    def __init__(self, action: str, reason: str) -> None:
        self.action = action
        self.reason = reason

    @property
    def denied(self) -> bool:
        return self.action == "deny"

    @property
    def needs_confirmation(self) -> bool:
        return self.action == "confirm"


class _FallbackPolicy:
    """The same floor, without NOVA's module: deny outside the roots, deny system paths."""

    @staticmethod
    def check_write(path, roots):
        try:
            resolved = Path(path).expanduser().resolve()
        except (OSError, RuntimeError) as error:
            return _Verdict("deny", f"unresolvable path ({error})")
        if any(part.casefold() in PROTECTED_DIR_NAMES for part in resolved.parts):
            return _Verdict("deny", "a protected system location")
        if resolved.suffix.casefold() in PROTECTED_SUFFIXES:
            return _Verdict("deny", "boot and driver files are never writable")
        for root in roots or ():
            try:
                resolved.relative_to(Path(root).expanduser().resolve())
                return _Verdict("allow", "inside a declared work root")
            except (ValueError, OSError):
                continue
        return _Verdict("deny", "outside every declared work root")

    @staticmethod
    def check_command(command, roots):
        low = " ".join(str(command or "").lower().split())
        denied = ("format ", "diskpart", "bcdedit", "bootrec", "reg add", "reg delete",
                  "shutdown", "takeown", "icacls", "vssadmin delete", "set-mppreference",
                  "netsh advfirewall")
        if any(token in low for token in denied):
            return _Verdict("deny", "a command NOVA never runs")
        confirms = ("del ", "rm ", "rmdir", "remove-item", "move ", "git reset --hard",
                    "git push", "pip install", "npm install", "curl", "wget", "taskkill")
        if any(token in low for token in confirms):
            return _Verdict("confirm", "destructive or networked, so the user must see it")
        return _Verdict("allow", "read-only or a project toolchain command")


_FALLBACK_POLICY = _FallbackPolicy()


def detect_language(path: str) -> str:
    p = path.lower()
    if p.endswith(".py"):                                   return "python"
    if p.endswith((".js", ".mjs", ".cjs")):                 return "javascript"
    if p.endswith((".jsx",)):                               return "jsx"
    if p.endswith(".ts"):                                   return "typescript"
    if p.endswith(".tsx"):                                  return "tsx"
    if p.endswith((".html", ".htm")):                       return "html"
    if p.endswith((".css", ".scss", ".sass", ".less")):     return "css"
    if p.endswith((".cpp", ".cc", ".cxx", ".hpp", ".hxx")): return "cpp"
    if p.endswith(".h"):                                    return "c"
    if p.endswith(".c"):                                    return "c"
    if p.endswith(".rs"):                                   return "rust"
    if p.endswith(".go"):                                   return "go"
    if p.endswith(".java"):                                 return "java"
    if p.endswith(".cs"):                                   return "csharp"
    if p.endswith(".json"):                                 return "json"
    if p.endswith((".yml", ".yaml")):                       return "yaml"
    if p.endswith(".toml"):                                 return "toml"
    if p.endswith((".md", ".txt", ".rst")):                 return "text"
    if p.endswith((".sh", ".bash")):                        return "shell"
    if p.endswith((".ini", ".cfg")):                        return "ini"
    return "other"


CODE_LANGS = {"python", "javascript", "jsx", "typescript", "tsx", "html", "css",
              "cpp", "c", "rust", "go", "java", "csharp"}


# ===========================================================================
# 4. SYNTAX VALIDATION - cheap, local, runs at the edit
# ===========================================================================

DELIMITERS = {"(": ")", "[": "]", "{": "}"}


def _strip_strings_and_comments(src: str, lang: str) -> str:
    """Remove string bodies and comments so delimiter counting is meaningful."""
    out: List[str] = []
    i, n = 0, len(src)
    line_comment = "//" if lang != "python" else "#"
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "*" and lang != "python":
            end = src.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        if src.startswith(line_comment, i):
            end = src.find("\n", i)
            i = n if end < 0 else end
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            triple = lang == "python" and src.startswith(quote * 3, i)
            if triple:
                end = src.find(quote * 3, i + 3)
                i = n if end < 0 else end + 3
                continue
            j = i + 1
            while j < n:
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == quote:
                    break
                if src[j] == "\n" and quote != "`":
                    break
                j += 1
            i = j + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def balance_check(src: str, lang: str) -> Optional[str]:
    """Return an error string when delimiters do not balance, else None."""
    stripped = _strip_strings_and_comments(src, lang)
    stack: List[Tuple[str, int]] = []
    line = 1
    for ch in stripped:
        if ch == "\n":
            line += 1
        elif ch in DELIMITERS:
            stack.append((ch, line))
        elif ch in DELIMITERS.values():
            if not stack:
                return f"unmatched closing {ch!r} at line {line}"
            opener, opened_at = stack.pop()
            if DELIMITERS[opener] != ch:
                return (f"mismatched {opener!r} opened at line {opened_at} "
                        f"closed by {ch!r} at line {line}")
    if stack:
        opener, opened_at = stack[-1]
        return f"unclosed {opener!r} opened at line {opened_at}"
    return None


class Validator:
    """Syntax checking per language, with graceful degradation."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.node = shutil.which("node")
        # Prefer the compiler a project like this actually builds with. clang++ first
        # would pick up MSVC's STL headers on Windows, which static-assert that the
        # compiler is Clang 22+, and then refuse every edit for a reason that has
        # nothing to do with the edit.
        self.clang = (shutil.which("g++") or shutil.which("clang++")
                      or shutil.which("clang") or shutil.which("cl"))
        self.notes: List[str] = []

    def check(self, path: str, source: str) -> Optional[str]:
        lang = detect_language(path)
        try:
            if lang == "python":
                return self._python(source)
            if lang == "json":
                return self._json(source)
            if lang in ("javascript", "jsx", "typescript", "tsx"):
                return self._js(path, source, lang)
            if lang in ("cpp", "c"):
                return self._cc(path, source, lang)
            if lang in ("css",):
                return balance_check(source, "css")
            if lang in ("html",):
                return balance_check(source, "html")
            if lang in CODE_LANGS:
                return balance_check(source, lang)
            return None                                     # text/config: nothing to check
        except Exception as exc:                            # noqa: BLE001 - never block on a checker bug
            self.notes.append(f"validator skipped {path}: {exc}")
            return None

    # -- per language ------------------------------------------------------
    @staticmethod
    def _python(source: str) -> Optional[str]:
        try:
            ast.parse(source)
            return None
        except SyntaxError as exc:
            return f"SyntaxError line {exc.lineno}: {exc.msg}"

    @staticmethod
    def _json(source: str) -> Optional[str]:
        try:
            json.loads(source)
            return None
        except json.JSONDecodeError as exc:
            return f"JSON error line {exc.lineno} col {exc.colno}: {exc.msg}"

    def _js(self, path: str, source: str, lang: str) -> Optional[str]:
        bal = balance_check(source, lang)
        if bal:
            return bal
        if not self.node:
            return None
        tmp = None
        try:
            suffix = ".ts" if lang in ("typescript", "tsx") else ".js"
            with tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False,
                                             encoding="utf-8") as fh:
                fh.write(source)
                tmp = fh.name
            proc = subprocess.run([self.node, "--check", tmp], capture_output=True,
                                  text=True, timeout=60)
            if proc.returncode != 0:
                msg = (proc.stderr or proc.stdout).strip().splitlines()
                msg = [m for m in msg if "SyntaxError" in m or "Error" in m] or msg[-3:]
                # A missing module is an environment problem, not a syntax problem.
                if msg and all("Cannot find module" in m for m in msg):
                    return None
                return "JS syntax: " + " ".join(m.strip() for m in msg)[:400]
            return None
        except Exception:                                   # noqa: BLE001
            return None
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def _cc(self, path: str, source: str, lang: str) -> Optional[str]:
        bal = balance_check(source, lang)
        if bal:
            return bal
        if not self.clang:
            return None
        tmp = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=Path(path).suffix or ".cpp",
                                             delete=False, encoding="utf-8") as fh:
                fh.write(source)
                tmp = fh.name
            proc = subprocess.run([self.clang, "-fsyntax-only", "-std=c++17", tmp],
                                  capture_output=True, text=True, timeout=90)
            if proc.returncode != 0:
                errs = [l for l in proc.stderr.splitlines() if "error:" in l]
                # Only an error that points at the file being checked is a statement
                # about this edit. Measured on Windows: the checker picked up MSVC's
                # STL headers, which static-assert "expected Clang 22 or newer", and
                # every C++ edit was refused over a header the edit never touched.
                # The tests still decide whether the change was right.
                name = Path(tmp).name
                in_this_file = [line for line in errs
                                if name in line or "syntax error" in line.lower()]
                if not in_this_file:
                    return None
                return "C/C++ syntax: " + " ".join(in_this_file[:3])[:400]
            return None
        except Exception:                                   # noqa: BLE001
            return None
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass


# ===========================================================================
# 5. REPO MAP - what the model is told before it is allowed to touch anything
# ===========================================================================

PY_IMPORT_RE = re.compile(r"^\s*(?:from\s+([\w\.]+)\s+import|import\s+([\w\.]+))", re.M)
JS_IMPORT_RE = re.compile(r"""(?:import\s[^;]*?from\s*['"]([^'"]+)['"]|require\(\s*['"]([^'"]+)['"]\s*\))""")
JS_SYMBOL_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function|class|const|let|var|interface|type|enum)\s+([A-Za-z_$][\w$]*)", re.M)
JSX_TAG_RE = re.compile(r"<([A-Z][\w\.]*)")


class RepoMap:
    """A cheap, honest picture of the project: tree, stack, entry points, symbols."""

    def __init__(self, root: Path, cfg: Config) -> None:
        self.root = root
        self.cfg = cfg
        self.files: List[str] = []
        self.truncated = False
        self._symbols: Dict[str, List[str]] = {}
        self._imports: Dict[str, List[str]] = {}

    # -- walking -----------------------------------------------------------
    def build(self) -> "RepoMap":
        found: List[str] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = sorted(d for d in dirnames
                                 if d not in self.cfg.protected_names and not d.startswith(".git"))
            for name in sorted(filenames):
                rel = str(Path(dirpath, name).relative_to(self.root)).replace(os.sep, "/")
                if is_protected(rel, self.cfg) and detect_language(rel) != "other":
                    continue
                if is_protected(rel, self.cfg):
                    continue
                found.append(rel)
                if len(found) >= self.cfg.max_repo_files:
                    self.truncated = True
                    break
            if self.truncated:
                break
        self.files = found
        return self

    # -- facts -------------------------------------------------------------
    def stack(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for f in self.files:
            lang = detect_language(f)
            if lang in CODE_LANGS:
                counts[lang] = counts.get(lang, 0) + 1
        return dict(sorted(counts.items(), key=lambda kv: -kv[1]))

    def code_files(self) -> List[str]:
        return [f for f in self.files if detect_language(f) in CODE_LANGS]

    def has(self, *names: str) -> Optional[str]:
        for name in names:
            for f in self.files:
                if f == name or f.endswith("/" + name):
                    return f
        return None

    def manifests(self) -> List[str]:
        wanted = ("pyproject.toml", "setup.py", "setup.cfg", "tox.ini", "requirements.txt",
                  "package.json", "tsconfig.json", "Cargo.toml", "CMakeLists.txt",
                  "Makefile", "build.gradle", "pom.xml", ".eslintrc", ".eslintrc.json",
                  ".eslintrc.js", "eslint.config.js", "next.config.js", "next.config.mjs",
                  "vite.config.ts", "vite.config.js", "index.html", "Dockerfile",
                  "pytest.ini", ".python-version", "go.mod", "requirements-dev.txt")
        return [f for f in self.files if Path(f).name in wanted]

    def entry_points(self) -> List[str]:
        out: List[str] = []
        exact = {"main.py", "__main__.py", "app.py", "manage.py", "run.py", "server.py",
                 "index.js", "index.ts", "main.js", "main.ts", "main.cpp", "main.c",
                 "main.rs", "src/main.tsx", "src/main.jsx", "src/index.tsx",
                 "src/index.js", "src/App.tsx", "src/App.jsx", "app/page.tsx",
                 "app/page.jsx", "pages/index.tsx", "pages/index.jsx"}
        for f in self.files:
            if f in exact or Path(f).name in exact:
                out.append(f)
        # python: any module with a __main__ guard
        for f in self.code_files():
            if detect_language(f) != "python" or f in out:
                continue
            try:
                src = (self.root / f).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if "__name__" in src and "__main__" in src:
                out.append(f)
            if len(out) >= 24:
                break
        return out[:24]

    def symbols(self, rel: str) -> List[str]:
        if rel in self._symbols:
            return self._symbols[rel]
        syms: List[str] = []
        try:
            src = (self.root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return syms
        lang = detect_language(rel)
        if lang == "python":
            try:
                tree = ast.parse(src)
            except SyntaxError:
                tree = None
            if tree is not None:
                for node in tree.body:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        syms.append(f"def {node.name}()")
                    elif isinstance(node, ast.ClassDef):
                        bases = ", ".join(getattr(b, "id", getattr(b, "attr", "?"))
                                          for b in node.bases)
                        syms.append(f"class {node.name}" + (f"({bases})" if bases else ""))
                        for sub in node.body:
                            if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                syms.append(f"    .{sub.name}()")
                    elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                        targets = getattr(node, "targets", [getattr(node, "target", None)])
                        for t in targets:
                            if isinstance(t, ast.Name):
                                syms.append(f"{t.id} = ...")
        elif lang in ("javascript", "jsx", "typescript", "tsx"):
            syms.extend(JS_SYMBOL_RE.findall(src)[:40])
            syms.extend(sorted({f"<{t}>" for t in JSX_TAG_RE.findall(src)})[:10])
        elif lang in ("cpp", "c"):
            for m in re.finditer(r"^\s*(?:[\w:<>,*&\s]+?)\s+([A-Za-z_]\w*)\s*\([^;]*\)\s*\{", src, re.M):
                syms.append(f"{m.group(1)}()")
            for m in re.finditer(r"^\s*(?:class|struct)\s+([A-Za-z_]\w*)", src, re.M):
                syms.append(f"class {m.group(1)}")
        self._symbols[rel] = syms[:60]
        return self._symbols[rel]

    def imports(self, rel: str) -> List[str]:
        if rel in self._imports:
            return self._imports[rel]
        try:
            src = (self.root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        mods: List[str] = []
        if detect_language(rel) == "python":
            for a, b in PY_IMPORT_RE.findall(src):
                mods.append((a or b).split(".")[0])
        else:
            for a, b in JS_IMPORT_RE.findall(src):
                mods.append(a or b)
        self._imports[rel] = sorted(set(m for m in mods if m))[:40]
        return self._imports[rel]

    # -- search ------------------------------------------------------------
    def search(self, needle: str, limit: int = 30, case_sensitive: bool = False) -> List[Dict[str, Any]]:
        if not needle or len(needle) < 2:
            return []
        hits: List[Dict[str, Any]] = []
        for rel in self.code_files():
            try:
                src = (self.root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            hay = src if case_sensitive else src.lower()
            pin = needle if case_sensitive else needle.lower()
            if pin not in hay:
                continue
            for i, line in enumerate(src.splitlines(), 1):
                probe = line if case_sensitive else line.lower()
                if pin in probe:
                    hits.append({"path": rel, "line": i, "text": line.strip()[:200]})
                    if len(hits) >= limit:
                        return hits
        return hits

    # -- relevance ---------------------------------------------------------
    @staticmethod
    def terms(task: str) -> List[str]:
        words = re.findall(r"[A-Za-z_][\w\.]{2,}", task.lower())
        stop = {"the", "and", "for", "with", "that", "this", "from", "into", "make",
                "should", "when", "then", "have", "will", "does", "your", "code",
                "file", "files", "test", "tests", "fix", "add", "please", "nova"}
        return [w for w in dict.fromkeys(words) if w not in stop][:14]

    def relevant(self, task: str, limit: int = 12) -> List[Tuple[str, int]]:
        terms = self.terms(task)
        scored: List[Tuple[str, int]] = []
        for rel in self.code_files():
            try:
                src = (self.root / rel).read_text(encoding="utf-8", errors="replace").lower()
            except OSError:
                continue
            score = sum(src.count(t) for t in terms)
            base = Path(rel).name.lower()
            if any(t in base for t in terms):
                score += 40
            if score:
                scored.append((rel, score))
        scored.sort(key=lambda kv: -kv[1])
        return scored[:limit]

    # -- rendering ---------------------------------------------------------
    def render(self, task: str = "", budget: Optional[int] = None) -> str:
        budget = budget or self.cfg.max_context_chars
        out: List[str] = []
        out.append(f"ROOT: {self.root}")
        stack = self.stack()
        out.append("STACK: " + (", ".join(f"{k} x{v}" for k, v in stack.items()) or "no source files"))
        out.append(f"FILES: {len(self.files)} tracked"
                   + (" (truncated)" if self.truncated else ""))
        mans = self.manifests()
        if mans:
            out.append("MANIFESTS: " + ", ".join(mans[:20]))
        eps = self.entry_points()
        if eps:
            out.append("ENTRY POINTS: " + ", ".join(eps))
        tests = [f for f in self.files if re.search(r"(^|/)(tests?|__tests__|spec)/|"
                                                     r"(test_|_test\.|\.test\.|\.spec\.)", f)]
        if tests:
            out.append(f"TEST FILES ({len(tests)}): " + ", ".join(tests[:30]))

        ranked = self.relevant(task) if task else []
        if ranked:
            out.append("\nMOST RELEVANT FILES (term frequency, then symbols):")
            for rel, score in ranked:
                out.append(f"\n--- {rel}  [score {score}]")
                for sym in self.symbols(rel)[:18]:
                    out.append("    " + sym)
                imps = self.imports(rel)
                if imps:
                    out.append("    imports: " + ", ".join(imps[:12]))
                if sum(len(l) + 1 for l in out) > budget * 0.55:
                    out.append("    ... (map truncated to fit the context budget)")
                    break

        out.append("\nTREE:")
        tree: Dict[str, List[str]] = {}
        for f in self.files:
            top = f.split("/")[0] if "/" in f else "."
            tree.setdefault(top, []).append(f)
        used = sum(len(l) + 1 for l in out)
        for top in sorted(tree, key=lambda k: (k == ".", k))[:40]:
            group = tree[top]
            out.append(f"  {top}/  ({len(group)} files)")
            for f in group[:12]:
                out.append(f"    {f}")
                used += len(f) + 7
                if used > budget:
                    out.append("  ... (tree truncated)")
                    break
            if used > budget:
                break
        return "\n".join(out)

    def snippets(self, paths: Sequence[str], budget: int) -> str:
        """File bodies for the files the plan names, clipped to the budget."""
        chunks: List[str] = []
        left = budget
        for rel in paths:
            if left <= 0:
                chunks.append("... (budget exhausted; use read_file for the rest)")
                break
            try:
                src = (self.root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                chunks.append(f"--- {rel}: (missing)")
                continue
            body = src[: min(left, self.cfg.max_file_read_chars)]
            suffix = "" if len(body) == len(src) else f"\n... ({len(src) - len(body)} chars cut)"
            block = f"--- {rel} ({len(src.splitlines())} lines)\n{body}{suffix}"
            chunks.append(block)
            left -= len(block)
        return "\n\n".join(chunks)


# ===========================================================================
# 6. TOOLCHAIN - the project's real commands, discovered not invented
# ===========================================================================

@dataclass
class Tool:
    kind: str            # test | build | lint | typecheck
    command: List[str]
    label: str
    cwd: str = "."

    def render(self) -> str:
        return " ".join(self.command)


# ---------------------------------------------------------------------------
# The environment a project's own scripts are allowed to see.
#
# A project's build and test scripts are code the user did not write. Passing
# NOVA's whole environment down to them would hand over every provider key, every
# token and every session variable that happens to be set, so the child gets an
# allowlist instead: what a build needs, and nothing that looks like a credential.
# ---------------------------------------------------------------------------
SAFE_ENV_NAMES = frozenset({
    "PATH", "PATHEXT", "COMSPEC", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR",
    "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
    "TEMP", "TMP", "TMPDIR", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
    "PROGRAMW6432", "COMMONPROGRAMFILES", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    "OS", "LANG", "LANGUAGE", "LC_ALL", "TERM", "SHELL", "PWD", "USER", "USERNAME",
    "VIRTUAL_ENV", "CONDA_PREFIX", "JAVA_HOME", "GOPATH", "GOROOT", "CARGO_HOME",
    "RUSTUP_HOME", "DOTNET_ROOT", "NODE_PATH", "MSYSTEM", "MINGW_PREFIX",
    "PYTHONUNBUFFERED", "PYTHONDONTWRITEBYTECODE", "CI",
})
SAFE_ENV_PREFIXES = (
    "NPM_CONFIG_", "npm_config_", "PIP_", "CONDA_", "LC_", "PYTHON", "JAVA_",
    "GO", "RUSTUP_", "CARGO_", "CC", "CXX", "CFLAGS", "CXXFLAGS", "LDFLAGS",
    "MAKEFLAGS", "NODE_", "MAVEN_", "GRADLE_", "DOTNET_", "NUGET_", "VCPKG_",
    "CHOCOLATEY", "MSYSTEM", "MINGW", "ANDROID_",
)
SECRET_ENV_NAMES = frozenset({
    "GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY", "GITHUB_TOKEN", "GH_TOKEN", "GIT_ASKPASS",
    "NOVA_CLOUD_ACCESS_TOKEN", "NOVA_FIREBASE_API_KEY", "NOVA_GOOGLE_CLIENT_ID",
    "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
    "AZURE_CLIENT_SECRET", "GOOGLE_APPLICATION_CREDENTIALS", "HF_TOKEN",
    "SUPABASE_KEY", "STRIPE_SECRET_KEY", "SSH_AUTH_SOCK", "PYPI_TOKEN",
})
SECRET_ENV_HINTS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL",
                    "AUTH", "SESSION", "COOKIE", "PRIVATE", "BEARER", "SIGNATURE",
                    "DSN", "CONNECTION_STRING")
OFFLINE_PROXY = "http://127.0.0.1:9"


def child_environment(extra_allowed: Sequence[str] = (), base: Optional[Mapping[str, str]] = None,
                      offline: bool = True) -> Dict[str, str]:
    """The environment a project's own script gets: an allowlist, never a copy."""
    source = dict(os.environ if base is None else base)
    allowed = {name for name in extra_allowed if str(name).strip()}
    out: Dict[str, str] = {}
    for name, value in source.items():
        upper = name.upper()
        if name in allowed:
            out[name] = value            # explicit, named opt-in wins
            continue
        if upper in SECRET_ENV_NAMES:
            continue
        if any(hint in upper for hint in SECRET_ENV_HINTS):
            continue
        if upper in SAFE_ENV_NAMES or upper.startswith(SAFE_ENV_PREFIXES):
            out[name] = value
    out.setdefault("PYTHONUNBUFFERED", "1")
    out.setdefault("CI", "1")
    out["NOVA_CODING"] = "1"
    if offline:
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy",
                     "https_proxy", "all_proxy"):
            out[name] = OFFLINE_PROXY
        out["NO_PROXY"] = ""
        out["no_proxy"] = ""
        out["NOVA_SCRIPTS_OFFLINE"] = "1"
    return out


class Toolchain:
    """Discovers what this project actually uses to test, build, lint and typecheck."""

    def __init__(self, root: Path, cfg: Config) -> None:
        self.root = root
        self.cfg = cfg
        self._detected: Optional[Dict[str, List[Tool]]] = None

    # -- detection ---------------------------------------------------------
    def detect(self, force: bool = False) -> Dict[str, List[Tool]]:
        if self._detected is not None and not force:
            return self._detected
        tools: Dict[str, List[Tool]] = {"test": [], "build": [], "lint": [], "typecheck": []}
        self._python(tools)
        self._node(tools)
        self._rust(tools)
        self._cc(tools)
        self._detected = tools
        return tools

    def primary_test(self) -> Optional[Tool]:
        tests = self.detect().get("test") or []
        return tests[0] if tests else None

    def _add(self, bucket: Dict[str, List[Tool]], kind: str, cmd: List[str], label: str) -> None:
        for existing in bucket[kind]:
            if existing.command == cmd:
                return
        bucket[kind].append(Tool(kind=kind, command=cmd, label=label))

    # -- python ------------------------------------------------------------
    def _python(self, bucket: Dict[str, List[Tool]]) -> None:
        py = sys.executable or "python"
        python_files = [f for f in self._files() if f.endswith(".py")]
        has_pytest_style = any(
            re.search(r"(^|/)(test_[^/]*\.py|[^/]*_test\.py)$", f)
            or "/tests/" in f"/{f}" or "/test/" in f"/{f}"
            for f in python_files)
        cfg_pytest = any(Path(f).name in ("pytest.ini", "tox.ini", "pyproject.toml", "setup.cfg")
                         for f in self._files())
        if has_pytest_style:
            self._add(bucket, "test", [py, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider"],
                      "pytest")
            self._add(bucket, "test", [py, "-m", "unittest", "discover", "-s", "tests", "-q"],
                      "unittest")
        elif cfg_pytest:
            self._add(bucket, "test", [py, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider"],
                      "pytest")
        if any(Path(f).name in ("mypy.ini", ".mypy.ini") for f in self._files()) or \
           any("mypy" in self._read(f) for f in self._files()
               if Path(f).name in ("pyproject.toml", "setup.cfg", "requirements-dev.txt")):
            self._add(bucket, "typecheck", [py, "-m", "mypy", "."], "mypy")
        if any(Path(f).name in ("ruff.toml", ".ruff.toml") for f in self._files()) or \
           any("ruff" in self._read(f) for f in self._files() if Path(f).name == "pyproject.toml"):
            self._add(bucket, "lint", [py, "-m", "ruff", "check", "."], "ruff")
        if any(Path(f).name == "setup.py" for f in self._files()):
            self._add(bucket, "build", [py, "setup.py", "build"], "setup.py build")

    # -- node / web --------------------------------------------------------
    def _node(self, bucket: Dict[str, List[Tool]]) -> None:
        pkg = self._find("package.json")
        names = {Path(f).name for f in self._files()}
        pm = "npm"
        if "pnpm-lock.yaml" in names:
            pm = "pnpm"
        elif "yarn.lock" in names:
            pm = "yarn"
        if pkg:
            data = self._json(pkg)
            scripts = (data or {}).get("scripts") or {}
            for kind, keys in (("test", ("test", "test:unit", "tests")),
                               ("build", ("build", "compile")),
                               ("lint", ("lint", "eslint")),
                               ("typecheck", ("typecheck", "type-check", "tsc"))):
                for key in keys:
                    body = str(scripts.get(key, ""))
                    if not body or "no test specified" in body:
                        continue
                    cmd = [pm, "run", key] if key != "test" else [pm, "test"]
                    self._add(bucket, kind, cmd, f"{pm} run {key}")
                    break
        if "tsconfig.json" in names:
            npx = ["npx", "--no-install", "tsc", "--noEmit"]
            self._add(bucket, "typecheck", npx, "tsc --noEmit")
        eslint_cfg = [f for f in names if f.startswith(".eslintrc") or f in ("eslint.config.js", "eslint.config.mjs")]
        if eslint_cfg and not bucket["lint"]:
            self._add(bucket, "lint", ["npx", "--no-install", "eslint", "."], "eslint")
        if "next.config.js" in names or "next.config.mjs" in names or "next.config.ts" in names:
            self._add(bucket, "build", [pm, "run", "build"], f"{pm} run build (next)")
        if "vite.config.ts" in names or "vite.config.js" in names:
            self._add(bucket, "build", [pm, "run", "build"], f"{pm} run build (vite)")

    # -- rust / c++ --------------------------------------------------------
    def _rust(self, bucket: Dict[str, List[Tool]]) -> None:
        if self._find("Cargo.toml"):
            self._add(bucket, "test", ["cargo", "test", "--quiet"], "cargo test")
            self._add(bucket, "build", ["cargo", "build", "--quiet"], "cargo build")

    def _cc(self, bucket: Dict[str, List[Tool]]) -> None:
        if self._find("CMakeLists.txt"):
            self._add(bucket, "build",
                      ["cmake", "-S", ".", "-B", "build", "-DCMAKE_BUILD_TYPE=Debug"], "cmake configure")
            self._add(bucket, "build", ["cmake", "--build", "build"], "cmake build")
        if self._find("Makefile") and not self._find("CMakeLists.txt"):
            make = self._read("Makefile")
            if re.search(r"^test:", make, re.M):
                self._add(bucket, "test", ["make", "test"], "make test")
            else:
                self._add(bucket, "build", ["make"], "make")

    # -- helpers -----------------------------------------------------------
    def _files(self) -> List[str]:
        out: List[str] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d not in self.cfg.protected_names]
            for name in filenames:
                out.append(str(Path(dirpath, name).relative_to(self.root)).replace(os.sep, "/"))
                if len(out) >= self.cfg.max_repo_files:
                    return out
        return out

    def _find(self, name: str) -> Optional[str]:
        for f in self._files():
            if Path(f).name == name:
                return f
        return None

    def _read(self, rel: str) -> str:
        try:
            return (self.root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def _json(self, rel: str) -> Optional[Dict[str, Any]]:
        try:
            return json.loads(self._read(rel))
        except Exception:                                    # noqa: BLE001
            return None

    # -- running -----------------------------------------------------------
    @staticmethod
    def _executable_argv(command: Sequence[str]) -> List[str]:
        """Make a .cmd/.bat shim runnable on Windows.

        npm, npx, tsc and friends are .cmd wrappers on Windows, and Popen with
        shell=False cannot execute those directly: it raises FileNotFoundError even
        though the tool is on PATH. Running them through cmd /c is what a person's
        terminal does. Measured: this is why the JavaScript check failed on the
        windows-latest runner while passing on Linux.
        """
        argv = list(command)
        if os.name != "nt" or not argv:
            return argv
        resolved = shutil.which(argv[0])
        if resolved and resolved.lower().endswith((".cmd", ".bat")):
            return ["cmd", "/c", *argv]
        return argv

    def run(self, tool: Tool, timeout: Optional[int] = None,
            cancel: Optional[Any] = None) -> CommandResult:
        """Run one command, killing it within a second when the run is stopped."""
        timeout = timeout or self.cfg.test_timeout
        started = time.time()
        # Never a copy of NOVA's environment: the project's script is untrusted code.
        env = child_environment(self.cfg.allow_env, offline=self.cfg.offline_scripts)
        command = self._executable_argv(tool.command)
        try:
            proc = subprocess.Popen(
                command, cwd=str(self.root), stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, env=env, shell=False,
            )
        except FileNotFoundError as exc:
            return CommandResult(command=tool.render(), exit_code=127,
                                 duration=time.time() - started,
                                 output=f"Command not available: {exc}")
        except Exception as exc:                             # noqa: BLE001
            return CommandResult(command=tool.render(), exit_code=1,
                                 duration=time.time() - started,
                                 output=f"{type(exc).__name__}: {exc}")
        chunks: List[str] = []
        reader = threading.Thread(target=lambda: chunks.append(proc.communicate()[0] or ""),
                                  daemon=True)
        reader.start()
        timed_out = False
        stopped = False
        while reader.is_alive():
            reader.join(0.25)
            if cancel is not None and cancel.is_set():
                stopped = True
                proc.kill()
                reader.join(5)
                break
            if time.time() - started > timeout:
                timed_out = True
                proc.kill()
                reader.join(5)
                break
        output = (chunks[0] if chunks else "").strip()
        if stopped:
            return CommandResult(command=tool.render(), exit_code=130,
                                 duration=time.time() - started,
                                 output=(output + "\nStopped by the user.").strip())
        if timed_out:
            return CommandResult(command=tool.render(), exit_code=124,
                                 duration=time.time() - started,
                                 output=(output + f"\nTimed out after {timeout}s.").strip(),
                                 timed_out=True)
        return CommandResult(command=tool.render(), exit_code=proc.returncode or 0,
                             output=output, duration=time.time() - started,
                             ok=(proc.returncode or 0) == 0)

    def run_tests(self, cancel: Optional[Any] = None) -> TestReport:
        """Run the first test command that actually exists on this machine."""
        candidates = self.detect().get("test") or []
        if not candidates:
            return TestReport(ran=False, ok=False, output="No test command discovered.")
        last: Optional[TestReport] = None
        for tool in candidates:
            res = self.run(tool, cancel=cancel)
            missing = re.search(r"No module named|command not found|not recognized|"
                                r"Command not available|ENOENT", res.output or "")
            # pytest exits 5 when a directory has no Python tests: that is the wrong
            # command for this project, not a failing test. Try the next candidate.
            empty = re.search(r"no tests ran|no tests collected|collected 0 items",
                              res.output or "", re.IGNORECASE)
            report = TestReport(command=res.command, ran=True, ok=res.ok, exit_code=res.exit_code,
                                duration=res.duration, output=res.output,
                                failures=FailureParser.parse(res.output, res.exit_code))
            if res.ok:
                return report
            last = report
            if missing or empty:
                continue                      # try the next candidate tool
            return report
        return last or TestReport(ran=False, output="No runnable test command.")


    # -- dependencies ------------------------------------------------------
    def dependency_manifest(self) -> Optional[Tuple[str, str]]:
        """The project's own declaration of what it needs, if it has one."""
        if (self.root / "requirements.txt").is_file():
            return ("python", "requirements.txt")
        pyproject = self.root / "pyproject.toml"
        if pyproject.is_file():
            text = pyproject.read_text(encoding="utf-8", errors="replace")
            if re.search(r"^\s*\[project\]", text, re.MULTILINE) and "dependencies" in text:
                return ("python", "pyproject.toml")
        if (self.root / "package.json").is_file():
            return ("node", "package.json")
        return None

    def ensure_dependencies(self, cancel: Optional[Any] = None,
                            progress: Optional[Callable[[str], None]] = None) -> str:
        """Install only what the manifest declares, into the project itself.

        Never an arbitrary command invented by the model: the arguments come from
        the manifest's filename and nothing else. Python goes into <root>/.venv,
        Node into <root>/node_modules. Nothing is installed system-wide.
        """
        if not self.cfg.allow_dependency_install:
            return "Dependency install is disabled in this configuration."
        manifest = self.dependency_manifest()
        if not manifest:
            return "No dependency manifest in this project, so nothing was installed."
        kind, name = manifest
        note = progress or (lambda message: None)
        if kind == "python":
            venv_dir = self.root / ".venv"
            python = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            if not python.exists():
                note(f"creating a project-local environment in {venv_dir.name}")
                created = self.run(Tool(kind="build",
                                        command=[sys.executable, "-m", "venv", str(venv_dir)],
                                        label="venv"), timeout=300, cancel=cancel)
                if not created.ok:
                    return f"Could not create the project environment: {created.tail(6)}"
            command = [str(python), "-m", "pip", "install", "--disable-pip-version-check",
                       "--no-input"]
            command += ["-r", str(self.root / name)] if name == "requirements.txt" else ["-e", "."]
        else:
            command = ["npm", "install", "--no-audit", "--no-fund"]
        note("installing from " + name)
        result = self.run(Tool(kind="build", command=command, label=f"install {name}"),
                          timeout=self.cfg.dependency_timeout, cancel=cancel)
        if result.ok:
            return f"Installed the dependencies declared in {name}."
        return f"Installing from {name} failed (exit {result.exit_code}): {result.tail(8)}"


class FailureParser:
    """Turn raw command output into a short list of located failures."""

    PYTEST_FAILED = re.compile(r"^(?:FAILED|ERROR)\s+([^\s:]+(?:::[^\s]+)*)(?:\s+-\s+(.*))?$", re.M)
    PYTEST_LOC = re.compile(r"^([\w\./\-]+\.py):(\d+):\s*(.*)$", re.M)
    UNITTEST_FAIL = re.compile(r"^(?:FAIL|ERROR):\s+(\w+)\s+\(([\w\.]+)\)", re.M)
    PY_TRACE = re.compile(r'File "([^"]+)", line (\d+)', re.M)
    JEST_FAIL = re.compile(r"^\s*(?:●|✕|×)\s+(.+?)(?:\s*›\s*(.+))?$", re.M)
    TSC_ERR = re.compile(r"^([^\s(]+)\((\d+),(\d+)\):\s+error\s+(TS\d+):\s*(.*)$", re.M)
    GCC_ERR = re.compile(r"^([^\s:]+):(\d+):(?:(\d+):)?\s*(?:fatal\s+)?error:\s*(.*)$", re.M)
    CARGO_ERR = re.compile(r"^error(?:\[(\w+)\])?:\s*(.*)$", re.M)
    CARGO_LOC = re.compile(r"^\s*-->\s*([^\s:]+):(\d+):(\d+)", re.M)

    @classmethod
    def parse(cls, output: str, exit_code: int = 1) -> List[Failure]:
        out = output or ""
        fails: List[Failure] = []

        for test, msg in cls.PYTEST_FAILED.findall(out):
            fails.append(Failure(test=test, message=(msg or "").strip()[:300]))
        for path, line, msg in cls.PYTEST_LOC.findall(out):
            fails.append(Failure(path=path, line=int(line), message=msg.strip()[:300]))

        if not fails:
            for name, where in cls.UNITTEST_FAIL.findall(out):
                loc_path, loc_line = "", 0
                trace = cls.PY_TRACE.findall(out)
                if trace:
                    loc_path, loc_line = trace[-1][0], int(trace[-1][1])
                fails.append(Failure(test=f"{where}.{name}", path=loc_path, line=loc_line,
                                     message="test failed"))

        if not fails:
            for path, line, _col, code, msg in cls.TSC_ERR.findall(out):
                fails.append(Failure(path=path, line=int(line), message=f"{code}: {msg}"[:300]))

        if not fails:
            for path, line, _col, msg in cls.GCC_ERR.findall(out):
                fails.append(Failure(path=path, line=int(line), message=msg[:300]))

        if not fails:
            cargo = cls.CARGO_ERR.findall(out)
            locs = cls.CARGO_LOC.findall(out)
            for i, (code, msg) in enumerate(cargo[:6]):
                path, line = ("", 0)
                if i < len(locs):
                    path, line = locs[i][0], int(locs[i][1])
                fails.append(Failure(path=path, line=line,
                                     message=(f"[{code}] {msg}" if code else msg)[:300]))

        if not fails:
            for name in cls.JEST_FAIL.findall(out)[:10]:
                fails.append(Failure(test=" ".join(x for x in name if x)[:200],
                                     message="assertion failed"))

        if not fails and exit_code != 0:
            lines = [l.strip() for l in out.strip().splitlines() if l.strip()]
            tail = " / ".join(lines[-3:])[:400] if lines else "no output"
            fails.append(Failure(message=tail))
        return fails[:20]


# ===========================================================================
# 7. GIT CHECKPOINT - reversible before the first edit
# ===========================================================================

class Checkpoints:
    """Records HEAD plus a patch of the dirty tree, so one call undoes the run."""

    def __init__(self, root: Path, cfg: Config) -> None:
        self.root = root
        self.cfg = cfg
        self.git = shutil.which("git")
        self.is_repo = bool(self.git) and self._git("rev-parse", "--is-inside-work-tree").strip() == "true"

    def _git(self, *args: str) -> str:
        if not self.git:
            return ""
        try:
            proc = subprocess.run([self.git, *args], cwd=str(self.root), capture_output=True,
                                  text=True, timeout=60)
            return (proc.stdout or "") if proc.returncode == 0 else ""
        except Exception:                                    # noqa: BLE001
            return ""

    def create(self, label: str) -> str:
        """Returns a checkpoint id (a directory name) or "" when disabled."""
        if not self.cfg.checkpoint:
            return ""
        stamp = time.strftime("%Y%m%d-%H%M%S")
        safe = re.sub(r"[^\w\-]+", "_", label)[:40]
        cp_id = f"{stamp}-{safe}"
        cp_dir = self.root / self.cfg.write_checkpoint_dir / cp_id
        cp_dir.mkdir(parents=True, exist_ok=True)
        head = self._git("rev-parse", "HEAD").strip() if self.is_repo else ""
        patch = self._git("diff", "--binary", "HEAD") if head else ""
        untracked = self._git("ls-files", "--others", "--exclude-standard") if self.is_repo else ""
        meta = {
            "id": cp_id, "label": label, "created": stamp, "head": head,
            "is_git": self.is_repo, "root": str(self.root),
            "untracked": [u for u in untracked.splitlines() if u.strip()][:2000],
        }
        (cp_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        (cp_dir / "worktree.patch").write_text(patch, encoding="utf-8")
        return cp_id

    def restore(self, cp_id: str) -> str:
        cp_dir = self.root / self.cfg.write_checkpoint_dir / cp_id
        meta_path = cp_dir / "meta.json"
        if not meta_path.exists():
            raise HarnessError(f"No checkpoint named {cp_id!r} under {self.cfg.write_checkpoint_dir}.")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        notes: List[str] = []
        if meta.get("is_git") and meta.get("head"):
            self._git("checkout", "--", ".")
            patch = (cp_dir / "worktree.patch").read_text(encoding="utf-8")
            if patch.strip():
                tmp = cp_dir / "restore.patch"
                tmp.write_text(patch, encoding="utf-8")
                self._git("apply", "--whitespace=nowarn", str(tmp))
                notes.append("re-applied the pre-run working-tree patch")
            head_now = self._git("rev-parse", "HEAD").strip()
            if head_now and head_now != meta["head"]:
                self._git("reset", "--soft", meta["head"])
                notes.append(f"HEAD moved back to {meta['head'][:8]}")
            notes.append("git checkout -- . done")
        else:
            notes.append("no git repo: only the saved patch is available at "
                         f"{cp_dir / 'worktree.patch'}")
        return "; ".join(notes)


# ===========================================================================
# 8. EDIT ENGINE - surgical writes with validation at the edit
# ===========================================================================

class EditEngine:
    """Every mutation goes through here: exact match, unique match, validated."""

    def __init__(self, root: Path, cfg: Config, validator: Validator) -> None:
        self.root = root
        self.cfg = cfg
        self.validator = validator
        self.changes: List[Change] = []
        self.originals: Dict[str, str] = {}      # rel -> pre-run text ("" if it did not exist)
        self.refused: List[str] = []

    # -- reads -------------------------------------------------------------
    def abspath(self, rel: str) -> Path:
        rel = norm_rel(rel)
        target = self.root / rel
        if not within(self.root, target):
            raise HarnessError(f"Path escapes the repo: {rel!r}")
        return target

    def read(self, rel: str, start: int = 1, end: int = 0) -> str:
        path = self.abspath(rel)
        if not path.exists():
            raise HarnessError(f"No such file: {rel}")
        if path.is_dir():
            return self._list_dir(rel)
        text = path.read_text(encoding="utf-8", errors="replace")
        if start <= 1 and not end:
            if len(text) > self.cfg.max_file_read_chars:
                return text[: self.cfg.max_file_read_chars] + \
                    f"\n... ({len(text) - self.cfg.max_file_read_chars} chars cut; read a line range)"
            return text
        lines = text.splitlines()
        lo = max(1, start)
        hi = min(len(lines), end or len(lines))
        return "\n".join(f"{i:5d}| {lines[i - 1]}" for i in range(lo, hi + 1))

    def _list_dir(self, rel: str) -> str:
        base = self.root / rel
        rows = []
        for entry in sorted(base.iterdir()):
            tag = "dir " if entry.is_dir() else "file"
            size = "" if entry.is_dir() else f"  {entry.stat().st_size}B"
            rows.append(f"{tag} {entry.name}{size}")
        return "\n".join(rows) or "(empty directory)"

    # -- guards ------------------------------------------------------------
    def _guard(self, rel: str, new_text: str) -> None:
        if is_protected(rel, self.cfg):
            raise EditRejected(f"{rel} is protected (lockfile, secret, dependency tree or VCS metadata).")
        roots = self.cfg.work_roots or (str(self.root),)
        verdict = safety().check_write(str(self.root / rel), roots)
        if verdict.denied:
            raise EditRejected(f"{rel} refused by the safety floor: {verdict.reason}.")
        if len(new_text.encode("utf-8")) > self.cfg.max_write_bytes:
            raise EditRejected(f"{rel}: write of {len(new_text)} bytes exceeds the "
                               f"{self.cfg.max_write_bytes}-byte ceiling.")

    def _remember(self, rel: str) -> str:
        if rel in self.originals:
            return self.originals[rel]
        path = self.root / rel
        original = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
        self.originals[rel] = original
        return original

    def _commit(self, rel: str, new_text: str, action: str) -> Change:
        self._guard(rel, new_text)
        self._remember(rel)
        problem = self.validator.check(rel, new_text) if self.cfg.verify_before_edit else None
        if problem:
            self.refused.append(f"{rel}: {problem}")
            raise EditRejected(f"Rejected: {problem}. The file was not changed. "
                               f"Re-issue the edit with valid syntax.")
        path = self.abspath(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new_text, encoding="utf-8", newline="\n")
        old = self.originals.get(rel, "")
        added, removed = self._diff_counts(old, new_text)
        change = Change(path=rel, action=action, added=added, removed=removed,
                        backup="" if old else "(new file)")
        self.changes.append(change)
        return change

    @staticmethod
    def _diff_counts(old: str, new: str) -> Tuple[int, int]:
        if old == new:
            return 0, 0
        diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm=""))
        added = sum(1 for l in diff if l.startswith("+") and not l.startswith("+++"))
        removed = sum(1 for l in diff if l.startswith("-") and not l.startswith("---"))
        return added, removed

    # -- mutations ---------------------------------------------------------
    def create(self, rel: str, content: str) -> Change:
        rel = norm_rel(rel)
        path = self.abspath(rel)
        if path.exists() and path.read_text(encoding="utf-8", errors="replace").strip():
            raise EditRejected(f"{rel} already exists and is not empty. Use edit_file with an "
                               f"exact search block instead of overwriting a whole file.")
        return self._commit(rel, content, "created")

    def replace(self, rel: str, find: str, replace: str, occurrence: int = 0) -> Change:
        rel = norm_rel(rel)
        path = self.abspath(rel)
        if not path.exists():
            raise HarnessError(f"No such file: {rel}. Use write_file to create it.")
        text = path.read_text(encoding="utf-8", errors="replace")
        new_text, note = self._apply_find(text, find, replace, occurrence)
        change = self._commit(rel, new_text, "updated")
        if note:
            change.backup = note
        return change

    def delete(self, rel: str) -> Change:
        rel = norm_rel(rel)
        path = self.abspath(rel)
        if not path.exists():
            raise HarnessError(f"No such file: {rel}")
        self._guard(rel, "")
        self._remember(rel)
        old = self.originals.get(rel, "")
        path.unlink()
        change = Change(path=rel, action="deleted", removed=len(old.splitlines()))
        self.changes.append(change)
        return change

    # -- matching ----------------------------------------------------------
    def _apply_find(self, text: str, find: str, replace: str,
                    occurrence: int) -> Tuple[str, str]:
        if not find:
            raise EditRejected("Empty search block. Provide the exact text to replace.")
        note = ""
        count = text.count(find)
        if count == 1:
            return text.replace(find, replace, 1), note

        if count == 0:
            # tolerate CRLF and trailing-space differences, then report the nearest match
            norm_text = "\n".join(l.rstrip() for l in text.replace("\r\n", "\n").split("\n"))
            norm_find = "\n".join(l.rstrip() for l in find.replace("\r\n", "\n").split("\n"))
            if norm_text.count(norm_find) == 1:
                idx = norm_text.index(norm_find)
                rebuilt = norm_text[:idx] + replace + norm_text[idx + len(norm_find):]
                return rebuilt, "matched after normalising whitespace"
            close = difflib.get_close_matches(find, text.split("\n\n"), n=1, cutoff=0.5)
            hint = ""
            if close:
                hint = "\nThe closest text in the file is:\n---\n" + close[0][:600] + "\n---"
            raise EditRejected(
                "Search block not found in the file. Copy the exact current text, "
                "including indentation." + hint)

        if occurrence:
            if occurrence > count:
                raise EditRejected(f"Search block appears {count} time(s); "
                                   f"occurrence {occurrence} does not exist.")
            parts = text.split(find)
            rebuilt = find.join(parts[:occurrence]) + replace + find.join(parts[occurrence:])
            return rebuilt, f"replaced occurrence {occurrence} of {count}"

        raise EditRejected(
            f"Search block appears {count} times - it is ambiguous. Include more "
            f"surrounding lines so it matches exactly once, or pass occurrence=<n>.")

    # -- undo --------------------------------------------------------------
    def revert_all(self) -> str:
        restored = 0
        for rel, original in self.originals.items():
            path = self.root / rel
            try:
                if original == "":
                    if path.exists():
                        path.unlink()
                else:
                    path.write_text(original, encoding="utf-8", newline="\n")
                restored += 1
            except OSError:
                pass
        self.changes.clear()
        return f"reverted {restored} file(s)"

    def diff(self, rel: str) -> str:
        rel = norm_rel(rel)
        old = self.originals.get(rel)
        if old is None:
            return ""
        try:
            new = (self.root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            new = ""
        return "\n".join(difflib.unified_diff(old.splitlines(), new.splitlines(),
                                              fromfile=f"a/{rel}", tofile=f"b/{rel}",
                                              lineterm="", n=3))


# ===========================================================================
# 9. MODEL CLIENT - one call shape, three providers, no SDK
# ===========================================================================

@dataclass
class Reply:
    text: str = ""
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    raw: Dict[str, Any] = field(default_factory=dict)
    usage: Dict[str, int] = field(default_factory=dict)

    def first_call(self) -> Optional[Dict[str, Any]]:
        return self.tool_calls[0] if self.tool_calls else None


class ModelClient:
    """Talks to OpenAI, Anthropic, or a scripted stub. Stdlib only."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.scripted_handlers: List[Callable[[List[Dict[str, Any]]], Optional[Reply]]] = []

    # -- public ------------------------------------------------------------
    def complete(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None,
                 model: Optional[str] = None, temperature: Optional[float] = None) -> Reply:
        self.calls += 1
        model = model or self.cfg.model
        temperature = self.cfg.temperature if temperature is None else temperature
        if self.cfg.provider == "scripted":
            return self._scripted(messages, tools)
        if self.cfg.provider == "anthropic":
            return self._with_retries(self._anthropic, messages, tools, model, temperature)
        if self.cfg.api_style == "responses":
            return self._with_retries(self._openai_responses, messages, tools, model, temperature)
        if self.cfg.on_delta or self.cfg.on_tool_delta:
            # Real streaming: every callback is a piece the provider just sent.
            return self._with_retries(self._openai_chat_stream, messages, tools, model,
                                      temperature)
        return self._with_retries(self._openai_chat, messages, tools, model, temperature)

    # -- retries -----------------------------------------------------------
    def _with_retries(self, fn: Callable[..., Reply], *args: Any) -> Reply:
        last: Optional[Exception] = None
        for attempt in range(self.cfg.retries + 1):
            try:
                return fn(*args)
            except urllib.error.HTTPError as exc:
                body = ""
                try:
                    body = exc.read().decode("utf-8", "replace")[:600]
                except Exception:                            # noqa: BLE001
                    pass
                last = HarnessError(f"HTTP {exc.code} from the model API: {body}")
                if exc.code in (400, 401, 403, 404, 422):
                    raise last                               # our fault, retrying will not help
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last = HarnessError(f"Network problem reaching the model API: {exc}")
            if attempt < self.cfg.retries:
                time.sleep(1.5 * (attempt + 1))
        raise last or HarnessError("Model call failed.")

    # Groq sits behind Cloudflare, which refuses a request with no User-Agent
    # (HTTP 403, "error code: 1010"). Measured on the live endpoint, 12 Dec 2026.
    USER_AGENT = "NOVA-Coding/1.0 (Windows desktop assistant)"

    def _post(self, url: str, payload: Dict[str, Any], headers: Dict[str, str]) -> Dict[str, Any]:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", self.USER_AGENT)
        for k, v in headers.items():
            req.add_header(k, v)
        with urllib.request.urlopen(req, timeout=self.cfg.request_timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    # -- OpenAI chat completions -------------------------------------------
    def _openai_chat(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]],
                     model: str, temperature: float) -> Reply:
        key = self.cfg.key()
        if not key:
            raise ModelUnavailable(
                f"No API key: set {self.cfg.api_key_env} in the environment "
                f"(or a .env file loaded by your app).")
        payload: Dict[str, Any] = {
            "model": model,
            "messages": _wire_openai(messages),
            "temperature": temperature,
            "max_tokens": self.cfg.max_tokens,
        }
        if tools:
            payload["tools"] = [{"type": "function", "function": t} for t in tools]
            payload["tool_choice"] = "auto"
        data = self._post(self.cfg.base_url.rstrip("/") + "/chat/completions", payload,
                          {"Authorization": f"Bearer {key}"})
        msg = ((data.get("choices") or [{}])[0].get("message") or {})
        calls: List[Dict[str, Any]] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            calls.append({"id": tc.get("id", ""), "name": fn.get("name", ""),
                          "arguments": _safe_json(fn.get("arguments", "{}"))})
        usage = data.get("usage") or {}
        self._account(usage)
        return Reply(text=msg.get("content") or "", tool_calls=calls, raw=data,
                     usage={"prompt": usage.get("prompt_tokens", 0),
                            "completion": usage.get("completion_tokens", 0)})

    # -- OpenAI-compatible streaming ---------------------------------------
    def _openai_chat_stream(self, messages: List[Dict[str, Any]],
                            tools: Optional[List[Dict[str, Any]]],
                            model: str, temperature: float) -> Reply:
        """One streamed chat completion, deltas handed to the callbacks as they land.

        This is server-sent events, not a simulated typing effect: the loop below
        only moves when the provider sends another chunk, so a slow model makes a
        slow pane and a dead connection stalls it.
        """
        key = self.cfg.key()
        if not key:
            raise ModelUnavailable(
                f"No API key: set {self.cfg.api_key_env} in the environment "
                f"(or a .env file loaded by your app).")
        payload: Dict[str, Any] = {
            "model": model,
            "messages": _wire_openai(messages),
            "temperature": temperature,
            "max_tokens": self.cfg.max_tokens,
            "stream": True,
        }
        if tools:
            payload["tools"] = [{"type": "function", "function": t} for t in tools]
            payload["tool_choice"] = "auto"
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.cfg.base_url.rstrip("/") + "/chat/completions",
                                     data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "text/event-stream")
        req.add_header("Authorization", f"Bearer {key}")
        req.add_header("User-Agent", self.USER_AGENT)

        text_parts: List[str] = []
        slots: Dict[int, Dict[str, str]] = {}
        started: Dict[int, bool] = {}
        usage: Dict[str, Any] = {}
        with urllib.request.urlopen(req, timeout=self.cfg.request_timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line or not line.startswith("data:"):
                    continue
                chunk = line[len("data:"):].strip()
                if chunk == "[DONE]":
                    break
                try:
                    event = json.loads(chunk)
                except ValueError:
                    continue
                if event.get("usage"):
                    usage = event["usage"]
                for choice in event.get("choices") or []:
                    delta = choice.get("delta") or {}
                    piece = delta.get("content")
                    if piece:
                        text_parts.append(piece)
                        if self.cfg.on_delta:
                            try:
                                self.cfg.on_delta(piece)
                            except Exception:                     # noqa: BLE001
                                pass
                    for tc in delta.get("tool_calls") or []:
                        try:
                            index = int(tc.get("index") or 0)
                        except (TypeError, ValueError):
                            index = 0
                        slot = slots.setdefault(index, {"id": "", "name": "", "arguments": ""})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] = fn["name"]
                        fragment = fn.get("arguments") or ""
                        first = index not in started
                        if fragment:
                            slot["arguments"] += fragment
                        if first:
                            started[index] = True
                        if self.cfg.on_tool_delta and (first or fragment):
                            try:
                                self.cfg.on_tool_delta(fragment, index, first)
                            except Exception:                     # noqa: BLE001
                                pass

        calls: List[Dict[str, Any]] = [
            {"id": slot["id"], "name": slot["name"],
             "arguments": _safe_json(slot["arguments"] or "{}")}
            for _, slot in sorted(slots.items())
        ]
        self._account(usage)
        return Reply(text="".join(text_parts), tool_calls=calls,
                     usage={"prompt": usage.get("prompt_tokens", 0),
                            "completion": usage.get("completion_tokens", 0)})

    # -- OpenAI responses API ----------------------------------------------
    def _openai_responses(self, messages: List[Dict[str, Any]],
                          tools: Optional[List[Dict[str, Any]]], model: str,
                          temperature: float) -> Reply:
        key = self.cfg.key()
        if not key:
            raise ModelUnavailable(
                f"No API key: set {self.cfg.api_key_env} in the environment.")
        system = "\n\n".join(m["content"] for m in messages if m.get("role") == "system")
        items: List[Dict[str, Any]] = []
        for m in messages:
            role = m.get("role")
            if role == "system":
                continue
            if role == "tool":
                items.append({"type": "function_call_output",
                              "call_id": m.get("tool_call_id", ""),
                              "output": str(m.get("content", ""))})
            elif role == "assistant" and m.get("tool_calls"):
                for tc in m["tool_calls"]:
                    items.append({"type": "function_call", "call_id": tc.get("id", ""),
                                  "name": tc.get("name", ""),
                                  "arguments": json.dumps(tc.get("arguments", {}))})
                if m.get("content"):
                    items.append({"type": "message", "role": "assistant",
                                  "content": [{"type": "input_text", "text": m["content"]}]})
            else:
                items.append({"type": "message", "role": role or "user",
                              "content": [{"type": "input_text", "text": str(m.get("content", ""))}]})
        payload: Dict[str, Any] = {"model": model, "input": items,
                                   "temperature": temperature,
                                   "max_output_tokens": self.cfg.max_tokens}
        if system:
            payload["instructions"] = system
        if tools:
            payload["tools"] = [{"type": "function", "name": t["name"],
                                 "description": t["description"],
                                 "parameters": t["parameters"]} for t in tools]
            payload["tool_choice"] = "auto"
        data = self._post(self.cfg.base_url.rstrip("/") + "/responses", payload,
                          {"Authorization": f"Bearer {key}"})
        text_parts: List[str] = []
        calls: List[Dict[str, Any]] = []
        for item in data.get("output") or []:
            if item.get("type") == "function_call":
                calls.append({"id": item.get("call_id", ""), "name": item.get("name", ""),
                              "arguments": _safe_json(item.get("arguments", "{}"))})
            elif item.get("type") == "message":
                for part in item.get("content") or []:
                    if part.get("type") in ("output_text", "text"):
                        text_parts.append(part.get("text", ""))
        usage = data.get("usage") or {}
        self._account({"prompt_tokens": usage.get("input_tokens", 0),
                       "completion_tokens": usage.get("output_tokens", 0)})
        return Reply(text="\n".join(t for t in text_parts if t).strip(), tool_calls=calls, raw=data,
                     usage={"prompt": usage.get("input_tokens", 0),
                            "completion": usage.get("output_tokens", 0)})

    # -- Anthropic ---------------------------------------------------------
    def _anthropic(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]],
                   model: str, temperature: float) -> Reply:
        key = os.environ.get("ANTHROPIC_API_KEY", "").strip() or self.cfg.key()
        if not key:
            raise ModelUnavailable(
                "No API key: set ANTHROPIC_API_KEY in the environment.")
        system = "\n\n".join(m["content"] for m in messages if m.get("role") == "system")
        conv: List[Dict[str, Any]] = []
        for m in messages:
            role = m.get("role")
            if role == "system":
                continue
            if role == "tool":
                conv.append({"role": "user", "content": [{
                    "type": "tool_result", "tool_use_id": m.get("tool_call_id", ""),
                    "content": str(m.get("content", ""))}]})
            elif role == "assistant" and m.get("tool_calls"):
                blocks: List[Dict[str, Any]] = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": m["content"]})
                for tc in m["tool_calls"]:
                    blocks.append({"type": "tool_use", "id": tc.get("id", ""),
                                   "name": tc.get("name", ""), "input": tc.get("arguments", {})})
                conv.append({"role": "assistant", "content": blocks})
            else:
                conv.append({"role": role if role in ("user", "assistant") else "user",
                             "content": str(m.get("content", ""))})
        payload: Dict[str, Any] = {"model": model, "max_tokens": self.cfg.max_tokens,
                                   "temperature": temperature, "messages": conv}
        if system:
            payload["system"] = system
        if tools:
            payload["tools"] = [{"name": t["name"], "description": t["description"],
                                 "input_schema": t["parameters"]} for t in tools]
        data = self._post("https://api.anthropic.com/v1/messages", payload,
                          {"x-api-key": key, "anthropic-version": "2023-06-01"})
        text_parts: List[str] = []
        calls: List[Dict[str, Any]] = []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text_parts.append(block.get("text", ""))
            elif block.get("type") == "tool_use":
                calls.append({"id": block.get("id", ""), "name": block.get("name", ""),
                              "arguments": block.get("input") or {}})
        usage = data.get("usage") or {}
        self._account({"prompt_tokens": usage.get("input_tokens", 0),
                       "completion_tokens": usage.get("output_tokens", 0)})
        return Reply(text="\n".join(text_parts).strip(), tool_calls=calls, raw=data,
                     usage={"prompt": usage.get("input_tokens", 0),
                            "completion": usage.get("output_tokens", 0)})

    def _account(self, usage: Mapping[str, Any]) -> None:
        self.prompt_tokens += int(usage.get("prompt_tokens", 0) or 0)
        self.completion_tokens += int(usage.get("completion_tokens", 0) or 0)

    # -- scripted (offline selftest) ---------------------------------------
    def _scripted(self, messages: List[Dict[str, Any]],
                  tools: Optional[List[Dict[str, Any]]]) -> Reply:
        for handler in self.scripted_handlers:
            reply = handler(messages)
            if reply is not None:
                return reply
        return Reply(text="No scripted response matched this turn.")


def _safe_json(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
        return value if isinstance(value, dict) else {}
    except Exception:                                        # noqa: BLE001
        return {}


# ===========================================================================
# 10. TOOLS THE MODEL CAN CALL
# ===========================================================================

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "list_dir",
        "description": "List one directory of the repository. Use it when the map does not "
                       "show a folder you need.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Repo-relative directory, '.' for root."}},
            "required": ["path"]},
    },
    {
        "name": "read_file",
        "description": "Read a repo file. Always read a file before editing it. Use start/end "
                       "for a line range when the file is long.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "start": {"type": "integer", "description": "1-based first line, optional."},
            "end": {"type": "integer", "description": "last line, optional."}},
            "required": ["path"]},
    },
    {
        "name": "search_repo",
        "description": "Case-insensitive search for a literal string across source files. "
                       "Returns path, line number and the line. Use it to find where a symbol, "
                       "error message or route is defined.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"},
            "limit": {"type": "integer"}},
            "required": ["query"]},
    },
    {
        "name": "edit_file",
        "description": "Replace one exact block of text in an existing file. 'find' must match "
                       "the current file byte for byte, including indentation, and must appear "
                       "exactly once unless you pass occurrence. Prefer several small edits over "
                       "one large one. The file is syntax-checked immediately; a broken edit is "
                       "rejected and the file is left untouched.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "find": {"type": "string", "description": "Exact current text to replace."},
            "replace": {"type": "string", "description": "New text."},
            "occurrence": {"type": "integer",
                           "description": "1-based occurrence when the block repeats."}},
            "required": ["path", "find", "replace"]},
    },
    {
        "name": "write_file",
        "description": "Create a NEW file, or fill one that is empty. Refused for files that "
                       "already have content - edit those instead.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"}},
            "required": ["path", "content"]},
    },
    {
        "name": "delete_file",
        "description": "Delete one file. Needs human approval and is checkpointed.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                       "required": ["path"]},
    },
    {
        "name": "run_tests",
        "description": "Run the project's own test command (discovered, never invented). "
                       "Returns exit code, failure summary and the tail of the output.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "run_command",
        "description": "Run one non-interactive shell command in the repo root. Allowed for "
                       "read-only inspection and the project's own toolchain (git status/diff/log, "
                       "python -m ..., node, npm run, npx tsc, cargo, cmake, make, grep, ls). "
                       "Installs, network calls, pushes and destructive commands are refused.",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"},
            "timeout": {"type": "integer"}},
            "required": ["command"]},
    },
    {
        "name": "finish",
        "description": "Declare the task complete. Only valid after the tests pass. The harness "
                       "re-runs them anyway, so claiming success early just wastes a step.",
        "parameters": {"type": "object", "properties": {
            "summary": {"type": "string", "description": "What changed and why."}},
            "required": ["summary"]},
    },
]

MUTATING_TOOLS = frozenset({"edit_file", "write_file", "delete_file"})

SAFE_PREFIXES = (
    "git status", "git diff", "git log", "git show", "git blame", "git branch",
    "ls", "dir", "cat", "type", "head", "tail", "wc", "find", "grep", "rg", "awk", "sed -n",
    "python -m pytest", "python -m unittest", "python3 -m pytest", "python3 -m unittest",
    "python -m mypy", "python -m ruff", "python -m compileall", "py -m",
    "node ", "npx ", "npm run", "npm test", "pnpm ", "yarn ",
    "tsc", "cargo ", "cmake ", "make", "clang", "g++", "gcc", "pytest", "tox",
    "python --version", "node --version", "git --version",
)

DANGEROUS = (
    (r"\brm\s+-[a-z]*[rf]", "recursive delete"),
    (r"\bdel\s+/[fsq]", "recursive delete"),
    (r"\brmdir\s+/s", "recursive delete"),
    (r"\bformat\s+[a-z]:", "disk format"),
    (r"\bsudo\b", "privilege escalation"),
    (r"\bshutdown\b|\breboot\b", "system power"),
    (r"\bgit\s+push\b", "pushing to a remote"),
    (r"\bgit\s+reset\s+--hard\b", "discarding commits"),
    (r"\bgit\s+clean\s+-[a-z]*f", "deleting untracked files"),
    (r"\bgit\s+checkout\s+--\s+\.", "discarding the working tree"),
    (r":\(\)\s*\{", "fork bomb"),
    (r">\s*/dev/(sd|nvme|disk)", "raw device write"),
    (r"\bchmod\s+777\b", "world-writable permissions"),
    (r"\bchown\b", "ownership change"),
    (r"\bkill(all)?\b", "process kill"),
    (r"\bregistry\b|reg\s+add|reg\s+delete", "registry change"),
    (r"\bschtasks\b|\bcrontab\b", "scheduled task change"),
)

NETWORK = (
    (r"\bcurl\b", "network fetch"), (r"\bwget\b", "network fetch"),
    (r"\bpip\s+install\b", "package install"), (r"\bnpm\s+(i|install|ci)\b", "package install"),
    (r"\bpnpm\s+(add|install)\b", "package install"), (r"\byarn\s+(add|install)\b", "package install"),
    (r"\bgit\s+(clone|fetch|pull)\b", "network git"), (r"\bcargo\s+(add|install)\b", "package install"),
    (r"\bapt(-get)?\b|\bbrew\b|\bchoco\b|\bwinget\b", "system package install"),
)


def command_policy(command: str, cfg: Config) -> Optional[str]:
    """Return a refusal reason, or None when the command is allowed."""
    low = " ".join(command.lower().split())
    for pattern, why in DANGEROUS:
        if re.search(pattern, low):
            return f"refused: {why} is not something an agent should run unattended"
    if not cfg.allow_network:
        for pattern, why in NETWORK:
            if re.search(pattern, low):
                return (f"refused: {why} needs network access, which is off "
                        f"(set Config.allow_network=True to permit it)")
    if not cfg.allow_shell:
        return "refused: shell commands are disabled in this configuration"
    return None


def is_safe_command(command: str) -> bool:
    low = " ".join(command.lower().split())
    return any(low.startswith(p) or f" {p}" in low for p in SAFE_PREFIXES)


# ===========================================================================
# 11. PROMPTS - the part that actually changes how a model behaves
# ===========================================================================

SYSTEM_TEMPLATE = """You are the coding engine inside NOVA, a desktop assistant. You work on a real \
repository on the user's machine. Your job is to change code so that the project's own tests pass, \
and to report honestly.

REPOSITORY MAP
{repo_map}

TOOLCHAIN (discovered from this project, do not invent commands)
{commands}

RULES - each one exists because breaking it wastes the user's time
1. Read before you write. Never edit a file you have not read in this session.
2. Surgical edits. Use edit_file with an exact search block. Do not rewrite whole files, do not \
"clean up" code you were not asked about, do not reformat.
3. One idea per step. Small edits are checkable; a giant edit hides its own bug.
4. After a syntax rejection, re-read the exact lines and retry with the real text.
5. Run the tests to see the truth. After your change, call run_tests and read the output. \
A failing test is information, not an obstacle to route around.
6. Never weaken a test to make it pass, never delete a test, never add a skip, never catch-and-ignore \
an exception to hide a failure. If the test itself is wrong, say so and stop.
7. If the same failure survives two attempts, change approach: read the failing assertion, read the \
function under test, print the actual value. Do not repeat a guess.
8. Stay inside the task. No unrelated refactors, no new dependencies, no config rewrites.
9. You are not done until the tests pass. Then call finish with a short summary.
10. If the task cannot be done safely, call finish with an explanation instead of guessing.

HOW TO RESPOND
{format_instructions}
"""

NATIVE_FORMAT = """Call exactly one tool per turn using the provided tool definitions. \
Put any reasoning in the text field, then the tool call."""

JSON_FORMAT = """Reply with exactly one JSON object and nothing else - no prose before or after, \
no markdown fence:

{{"thought": "one short sentence of reasoning", "action": "TOOL_NAME", "args": {{...}}}}

TOOL_NAME is one of: {names}
Example: {{"thought": "Read the failing test first.", "action": "read_file", "args": {{"path": "tests/test_cart.py"}}}}
When the tests pass: {{"thought": "Green.", "action": "finish", "args": {{"summary": "..."}}}}"""

PLAN_PROMPT = """Task from the user:
{task}

Baseline verification: {baseline}

Before touching anything, produce a plan. Reply with exactly one JSON object:

{{"goal": "one sentence", "steps": ["step 1", "step 2", "..."], "files": ["repo/relative/paths you expect to touch"], "risk": "reversible|sensitive"}}

Keep it to at most 6 steps, each one an action you can verify. Name real files from the map."""

STUCK_PROMPT = """You have hit the same failure {count} times in a row:

{failures}

Repeating the same edit will not fix it. Change strategy now:
- read the failing test and the code it calls, end to end, before editing again;
- if the test asserts a value, print or reason out the actual value the code produces;
- if your last edit was reverted by the syntax checker, you are editing text that is not there;
- if the fix needs a design change, say so instead of patching symptoms.

Then make one different, smaller edit."""

FINAL_CHECK = """Verification is the harness's job now: it will run the tests itself. \
Reply with one JSON object: {"thought": "...", "action": "finish", "args": {"summary": "what you changed"}} \
only if you believe the tests pass, otherwise continue working."""


# ===========================================================================
# 12. THE HARNESS - map, plan, act, verify, iterate, report
# ===========================================================================

class CodingHarness:
    """The loop. Owns the repo, the tools, the budget and the honesty gate."""

    def __init__(self, repo: str | Path = ".", config: Optional[Config] = None,
                 on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
                 approve: Optional[Callable[[str, str], bool]] = None,
                 client: Optional[ModelClient] = None) -> None:
        self.cfg = config or Config()
        self.root = Path(repo).expanduser().resolve()
        if not self.root.exists() or not self.root.is_dir():
            raise HarnessError(f"Not a directory: {self.root}")
        self.on_event = on_event
        self.approve = approve
        self.client = client or ModelClient(self.cfg)
        self.validator = Validator(self.cfg)
        self.repo_map = RepoMap(self.root, self.cfg)
        self.toolchain = Toolchain(self.root, self.cfg)
        self.checkpoints = Checkpoints(self.root, self.cfg)
        self.engine = EditEngine(self.root, self.cfg, self.validator)
        self.events: List[Dict[str, Any]] = []
        self._checkpoint_id = ""
        self._blocked_reason = ""
        self._test_runs = 0
        self._read: set = set()
        self._dirty = False
        self._cancel = threading.Event()
        self._installed = False
        self._edits_since_test = 0
        self._last_report: Optional[TestReport] = None
        self.graph = None
        self.failures = FailureMemory(self.root)

    # -- public ------------------------------------------------------------
    def stop(self) -> None:
        """Ask a running loop to stop now, mid-step, not at the next checkpoint."""
        self._cancel.set()

    @property
    def stopped(self) -> bool:
        return self._cancel.is_set()

    def run(self, task: str) -> CodingResult:
        started = time.time()
        result = CodingResult(events=self.events)
        try:
            self._run(task, result)
        except ModelUnavailable as exc:
            result.status = "blocked"
            result.error = str(exc)
        except HarnessError as exc:
            if self._cancel.is_set():
                result.status = "failed"
                result.error = "Stopped by the user before the work was verified."
            else:
                result.status = "blocked" if self._blocked_reason else "failed"
                result.error = str(exc)
        except KeyboardInterrupt:
            result.status = "failed"
            result.error = "Interrupted."
        except Exception as exc:                             # noqa: BLE001 - never lose the report
            result.status = "failed"
            result.error = f"{type(exc).__name__}: {exc}"
            if self.cfg.verbose:
                result.error += "\n" + traceback.format_exc()
        finally:
            result.duration = time.time() - started
            result.changes = list(self.engine.changes)
            result.checkpoint = self._checkpoint_id
            result.text = result.summary()
        return result

    def plan(self, task: str) -> Plan:
        self.repo_map.build()
        self.toolchain.detect()
        baseline = "not run (verify_before_edit=False)"
        return self._make_plan(task, baseline)

    def restore(self, checkpoint_id: str) -> str:
        return self.checkpoints.restore(checkpoint_id)

    def doctor(self) -> str:
        self.repo_map.build()
        tools = self.toolchain.detect()
        lines = [
            "NOVA CODING - environment check",
            f"repo:        {self.root}",
            f"git:         {shutil.which('git') or 'missing (checkpoints fall back to a patch file)'}",
            f"node:        {shutil.which('node') or 'missing (JS/TS syntax uses the balance check only)'}",
            f"clang/g++:   {self.validator.clang or 'missing (C/C++ syntax uses the balance check only)'}",
            f"python:      {sys.executable}",
            f"api key:     {'present' if self.cfg.key() else 'MISSING - set ' + self.cfg.api_key_env}",
            f"model:       {self.cfg.provider}/{self.cfg.model}",
            f"files:       {len(self.repo_map.files)}",
            f"stack:       {self.repo_map.stack() or 'no source files found'}",
        ]
        for kind in ("test", "build", "lint", "typecheck"):
            found = tools.get(kind) or []
            lines.append(f"{kind + ':':<13}" + (", ".join(t.render() for t in found) or "none discovered"))
        return "\n".join(lines)

    # -- internals ---------------------------------------------------------
    def _event(self, stage: str, detail: str = "", **extra: Any) -> None:
        payload = {"stage": stage, "detail": detail, "t": time.time()}
        payload.update(extra)
        self.events.append(payload)
        if self.cfg.verbose and detail:
            print(f"[{stage}] {detail}", file=sys.stderr)
        if self.on_event:
            try:
                self.on_event(payload)
            except Exception:                                # noqa: BLE001
                pass

    def _run(self, task: str, result: CodingResult) -> None:
        task = (task or "").strip()
        if not task:
            raise HarnessError("Empty task.")

        result.plan = Plan(goal=task)
        self.repo_map.build()
        self.toolchain.detect()
        self._event("map", f"{len(self.repo_map.files)} files, stack "
                           f"{', '.join(self.repo_map.stack()) or 'none'}")
        try:
            self.graph = build_graph(self.root, files=self.repo_map.code_files())
            call_sites = sum(len(v) for v in self.graph.calls.values())
            self._event(
                "graph",
                f"{len(self.graph.symbols)} symbols, {call_sites} call sites"
                + ("" if self.graph.exact else " (patterns only)"),
            )
        except Exception as exc:                             # noqa: BLE001
            # A graph is help, not a requirement. Say so and carry on.
            self.graph = None
            self._event("graph", f"skipped: {type(exc).__name__}: {exc}")

        tests_before: Optional[TestReport] = None
        if self.cfg.verify_before_edit:
            tests_before = self._run_tests(label="baseline")
        result.tests_before = tests_before
        baseline_text = self._baseline_text(tests_before)
        # A green tree can take a burst of edits before it is checked again: a
        # change that spans files is one operation. A red tree is a repair loop,
        # where every edit has to be measured, so the batch is one.
        green_start = tests_before is None or tests_before.ok
        batch_size = max(1, int(self.cfg.test_batch)) if green_start else 1

        plan = self._make_plan(task, baseline_text)
        result.plan = plan
        self._event("plan", plan.render())

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": self._system_prompt()},
            {"role": "user", "content":
                f"TASK: {task}\n\nYOUR PLAN (already shown to the user):\n{plan.render()}\n\n"
                f"BASELINE: {baseline_text}\n\nStart with a read. Then edit. Then verify."},
        ]

        sig_history: List[Tuple[str, ...]] = []
        stuck = 0
        claimed = ""
        steps = 0
        model = self.cfg.model

        while steps < self.cfg.max_steps:
            if self._cancel.is_set():
                raise HarnessError("Stopped by the user.")
            steps += 1
            result.steps = steps
            if len(self.engine.changes) >= self.cfg.max_edits:
                raise HarnessError(f"Edit budget exhausted ({self.cfg.max_edits}). Stopping.")
            reply = self.client.complete(messages, tools=self._tool_schema(), model=model)
            action, args, thought = self._parse_action(reply)
            if thought:
                self._event("think", thought)
            if not action:
                messages.append({"role": "assistant", "content": reply.text})
                messages.append({"role": "user", "content":
                                 "That reply had no usable tool call. Reply with exactly one JSON "
                                 'object: {"thought": "...", "action": "...", "args": {...}}'})
                continue

            target = str(args.get("path") or args.get("command") or "")
            self._event("act", f"{action} {json.dumps(args)[:300]}",
                        target=target, step=steps, max_steps=self.cfg.max_steps)
            if action == "finish":
                claimed = str(args.get("summary") or "")
                break

            # checkpoint BEFORE the first mutation, never after it
            if (action in MUTATING_TOOLS and not self._checkpoint_id
                    and self.cfg.checkpoint):
                self._checkpoint_id = self.checkpoints.create(task[:60] or "run")
                if self._checkpoint_id:
                    self._event("checkpoint", f"undo point: {self._checkpoint_id}")

            output, mutated = self._dispatch(action, args)
            self._dirty = self._dirty or mutated
            if mutated and self.engine.changes:
                change = self.engine.changes[-1]
                self._event(
                    "edit", change.line(), path=change.path, action=change.action,
                    added=change.added, removed=change.removed,
                    diff=self._change_diff(change),
                    content=self._file_text(change.path),
                )
            if action in ("run_command", "run_tests") and output:
                self._event("output", output[-6000:], command=target)
            self._append_exchange(messages, reply, action, output)

            if mutated:
                self._edits_since_test += 1
            if (mutated and self.cfg.stop_on_green
                    and self._edits_since_test >= batch_size):
                self._edits_since_test = 0
                self._dirty = False
                report = self._run_tests(label=f"after step {steps}")
                if (not report.ok and not self._installed
                        and self.cfg.allow_dependency_install
                        and re.search(r"ModuleNotFoundError|ImportError|Cannot find module"
                                      r"|ERR_MODULE_NOT_FOUND|no module named",
                                      report.output or "", re.IGNORECASE)):
                    self._installed = True
                    self._event("install", "a dependency is missing; installing from the manifest")
                    note = self.toolchain.ensure_dependencies(
                        cancel=self._cancel,
                        progress=lambda message: self._event("install", message))
                    self._event("install", note)
                    report = self._run_tests(label="after install")
                result.tests_after = report
                sig_history.append(report.signatures)
                if report.ok:
                    break
                stuck = self._stuck_round(sig_history, stuck)
                if stuck == 1:
                    messages.append({"role": "user", "content": STUCK_PROMPT.format(
                        count=len(sig_history), failures=self._failure_text(report))})
                elif stuck == 2 and self.cfg.escalate_model and model != self.cfg.escalate_model:
                    model = self.cfg.escalate_model
                    self._event("escalate", f"switching to {model}")
                    messages.append({"role": "user", "content":
                                     f"Escalating to {model}. Be more careful, read more, edit less."})
                elif stuck >= 3:
                    raise HarnessError(
                        "Same failure repeated three times; stopping instead of spinning. "
                        "Last failures: " + self._failure_text(report))

        if steps >= self.cfg.max_steps:
            self._event("budget", f"step budget {self.cfg.max_steps} reached")

        # ---- the honesty gate: the harness verifies, not the model --------
        final = result.tests_after
        if self.engine.changes and (final is None or not final.ok or self._dirty):
            final = self._run_tests(label="final")
        result.tests_after = final or tests_before
        self._self_review(result)
        if final is not None and not final.ok:
            for failure in (final.failures or [])[:5]:
                try:
                    self.failures.record(str(getattr(failure, "path", "") or ""),
                                         "test", failure.render())
                except Exception:                            # noqa: BLE001
                    pass
        self._decide(result, tests_before, final, claimed, task)
        self._event("result", f"{result.status}: {result.error or 'verified'}")

    def _decide(self, result: CodingResult, before: Optional[TestReport],
                after: Optional[TestReport], claimed: str, task: str) -> None:
        notes: List[str] = []
        if not self.engine.changes:
            result.status = "failed"
            result.error = ("No files were changed, so nothing was fixed. "
                            + (f"Model said: {claimed}" if claimed else "The model produced no edits."))
            return
        if after is None or not after.ran:
            result.status = "unverified"
            result.error = ("No test command could be discovered in this project, so the change "
                            "is not verified. Add a test or run the build yourself.")
            return
        if after.ok:
            result.status = "ok"
            if before is not None and before.ran and before.ok:
                notes.append("The suite was already passing before the change: this proves no "
                             "regression, not that new behaviour works.")
            if self.engine.refused:
                notes.append(f"{len(self.engine.refused)} edit(s) were rejected by the syntax "
                             f"checker during the run and never landed.")
            result.error = " ".join(notes)
        else:
            result.status = "failed"
            result.error = (f"Tests still failing after {len(self.engine.changes)} edit(s): "
                            + self._failure_text(after)[:600])

    @staticmethod
    def _baseline_text(report: Optional[TestReport]) -> str:
        if report is None:
            return "not run"
        if not report.ran:
            return "no test command discovered"
        if report.ok:
            return f"suite passing before any change ({report.command})"
        return (f"{len(report.failures)} failing before any change ({report.command}): "
                + "; ".join(f.render()[:120] for f in report.failures[:5]))

    @staticmethod
    def _failure_text(report: Optional[TestReport]) -> str:
        if not report:
            return "no report"
        rows = [f.render() for f in report.failures[:8]] or ["(no located failure)"]
        return "\n".join(f"- {r}" for r in rows) + "\n\nOutput tail:\n" + report.tail(25)

    @staticmethod
    def _stuck_round(history: List[Tuple[str, ...]], stuck: int) -> int:
        if len(history) < 2:
            return 0
        if history[-1] == history[-2]:
            return stuck + 1
        return 0

    def _change_diff(self, change: "Change") -> str:
        """The unified diff of a change that landed on disk, created files included."""
        if change.action == "updated":
            return self.engine.diff(change.path)
        if change.action == "created":
            text = self._file_text(change.path)
            return "".join(f"+{line}\n" for line in text.splitlines())
        return ""

    def _file_text(self, rel: str, limit: int = 40000) -> str:
        try:
            return (self.root / norm_rel(rel)).read_text(
                encoding="utf-8", errors="replace")[:limit]
        except (OSError, ValueError):
            return ""

    def _run_tests(self, label: str = "") -> TestReport:
        self._test_runs += 1
        report = self.toolchain.run_tests(cancel=self._cancel)
        self._last_report = report
        state = "PASS" if report.ok else ("no tests" if not report.ran else "FAIL")
        self._event("tests", f"{label or 'run'} -> {state}"
                             + (f" ({len(report.failures)} failures)" if report.ran and not report.ok else ""),
                    exit_code=report.exit_code, output=report.tail(30))
        return report

    # -- model plumbing ----------------------------------------------------
    def _use_native_tools(self) -> bool:
        mode = self.cfg.tool_mode
        if mode == "native":
            return True
        if mode == "json":
            return False
        return self.cfg.provider in ("openai", "anthropic")

    def _tool_schema(self) -> Optional[List[Dict[str, Any]]]:
        return TOOLS if self._use_native_tools() else None

    def _system_prompt(self) -> str:
        tools = self.toolchain.detect()
        rows = []
        for kind in ("test", "build", "lint", "typecheck"):
            for tool in tools.get(kind) or []:
                rows.append(f"  {kind:<10} {tool.render()}")
        fmt = NATIVE_FORMAT if self._use_native_tools() else JSON_FORMAT.format(
            names=", ".join(t["name"] for t in TOOLS))
        return SYSTEM_TEMPLATE.format(
            repo_map=self.repo_map.render(self._current_task, self.cfg.max_context_chars),
            commands="\n".join(rows) or "  none discovered",
            format_instructions=fmt,
        )

    _current_task: str = ""

    def _make_plan(self, task: str, baseline: str) -> Plan:
        self._current_task = task
        try:
            reply = self.client.complete(
                [{"role": "system", "content": self._system_prompt()},
                 {"role": "user", "content": PLAN_PROMPT.format(task=task, baseline=baseline)}],
                tools=None, temperature=0.1)
            data = _first_json(reply.text) or {}
        except HarnessError:
            raise
        except Exception:                                    # noqa: BLE001
            data = {}
        steps = [str(s)[:200] for s in (data.get("steps") or []) if str(s).strip()]
        files = [str(f)[:200] for f in (data.get("files") or []) if str(f).strip()]
        impact = ""
        if self.graph is not None:
            try:
                impact = self.graph.render(names_in(task), budget=1400)
            except Exception:                                # noqa: BLE001
                impact = ""
        advice = ""
        try:
            advice = self.failures.advice(files or [])
        except Exception:                                    # noqa: BLE001
            advice = ""
        if advice:
            impact = (impact + "\n\n" if impact else "") + advice
        return Plan(goal=str(data.get("goal") or task)[:300], steps=steps[:8],
                    files=files[:12], risk=str(data.get("risk") or "reversible"),
                    impact=impact, expected=self._expected_text(baseline))

    @staticmethod
    def _expected_text(baseline: str) -> str:
        """What the tests should say afterwards, in words a person can check."""
        text = (baseline or "").lower()
        if "no test command" in text:
            return ("no test command was found, so this run cannot be verified. NOVA will "
                    "say so rather than claim success.")
        if "fail" in text:
            return ("the failures in the baseline must be gone, and nothing that passed "
                    "before may fail afterwards.")
        return ("the suite passes now, so it must still pass afterwards, with no test "
                "skipped or deleted to get there.")

    def _self_review(self, result: CodingResult) -> None:
        """Read the run's own diff before the word done is used."""
        if not self.engine.changes:
            return
        diff = "\n".join(self._change_diff(change) for change in self.engine.changes)
        try:
            review = review_diff(diff, graph=self.graph,
                                 touched_files=[change.path for change in self.engine.changes])
        except Exception as exc:                             # noqa: BLE001
            self._event("review", f"skipped: {type(exc).__name__}: {exc}")
            return
        result.review = review
        self._event("review", review.render(), findings=len(review.findings),
                    fixes=len(review.fixes))

    @staticmethod
    def _parse_action(reply: Reply) -> Tuple[str, Dict[str, Any], str]:
        if reply.tool_calls:
            call = reply.tool_calls[0]
            return str(call.get("name") or ""), dict(call.get("arguments") or {}), reply.text.strip()
        data = _first_json(reply.text)
        if not data:
            return "", {}, reply.text.strip()[:400]
        name = str(data.get("action") or data.get("tool") or "").strip()
        args = data.get("args") or data.get("arguments") or {}
        if isinstance(args, str):
            args = _safe_json(args)
        thought = str(data.get("thought") or data.get("reasoning") or "").strip()
        return name, dict(args or {}), thought

    def _append_exchange(self, messages: List[Dict[str, Any]], reply: Reply,
                         action: str, output: str) -> None:
        if reply.tool_calls:
            messages.append({"role": "assistant", "content": reply.text or "",
                             "tool_calls": [{"id": c.get("id") or f"call_{len(messages)}",
                                             "name": c.get("name"),
                                             "arguments": c.get("arguments") or {}}
                                            for c in reply.tool_calls]})
            for c in reply.tool_calls:
                messages.append({"role": "tool",
                                 "tool_call_id": c.get("id") or f"call_{len(messages)}",
                                 "name": c.get("name"), "content": output})
        else:
            messages.append({"role": "assistant", "content": reply.text})
            messages.append({"role": "user", "content": f"RESULT of {action}:\n{output}"})
        # keep the transcript bounded
        budget = self.cfg.max_context_chars
        while sum(len(str(m.get("content") or "")) for m in messages) > budget * 2 and len(messages) > 6:
            for i, m in enumerate(messages):
                if m.get("role") in ("tool", "user") and i > 1:
                    messages.pop(i)
                    break
            else:
                break

    # -- dispatch ----------------------------------------------------------
    def _dispatch(self, action: str, args: Mapping[str, Any]) -> Tuple[str, bool]:
        name = (action or "").strip()
        try:
            if name == "list_dir":
                return self.engine.read(str(args.get("path") or ".")), False
            if name == "read_file":
                rel = norm_rel(str(args.get("path") or ""))
                text = self.engine.read(rel, int(args.get("start") or 1),
                                        int(args.get("end") or 0))
                self._read.add(rel)
                return text, False
            if name == "search_repo":
                hits = self.repo_map.search(str(args.get("query") or ""),
                                            int(args.get("limit") or 30))
                if not hits:
                    return "No matches.", False
                return "\n".join(f"{h['path']}:{h['line']}: {h['text']}" for h in hits), False
            if name == "edit_file":
                rel = norm_rel(str(args.get("path") or ""))
                if self.cfg.require_read_before_edit and rel not in self._read:
                    return (f"READ FIRST - you have not read {rel} in this session. Call "
                            f"read_file on it, then re-issue this edit against the exact text.",
                            False)
                if not self._approve("edit_file", rel):
                    return "Approval denied; the file was not changed.", False
                change = self.engine.replace(rel,
                                             str(args.get("find") or ""),
                                             str(args.get("replace") or ""),
                                             int(args.get("occurrence") or 0))
                return f"{change.line()} - syntax check passed.", True
            if name == "write_file":
                if not self._approve("write_file", str(args.get("path"))):
                    return "Approval denied; the file was not created.", False
                change = self.engine.create(str(args.get("path") or ""),
                                            str(args.get("content") or ""))
                return f"{change.line()} - syntax check passed.", True
            if name == "delete_file":
                if not self._approve("delete_file", str(args.get("path"))):
                    return "Approval denied; the file was kept.", False
                change = self.engine.delete(str(args.get("path") or ""))
                return f"{change.line()}", True
            if name == "run_tests":
                report = self._run_tests(label="requested")
                return self._test_summary(report), False
            if name == "run_command":
                return self._run_command(str(args.get("command") or ""),
                                         int(args.get("timeout") or self.cfg.test_timeout)), False
            return (f"Unknown tool {name!r}. Available: "
                    + ", ".join(t["name"] for t in TOOLS)), False
        except EditRejected as exc:
            try:
                self.failures.record(str(args.get("path") or ""), name, str(exc))
            except Exception:                                # noqa: BLE001
                pass
            return f"EDIT REJECTED - {exc}", False
        except HarnessError as exc:
            return f"ERROR - {exc}", False
        except Exception as exc:                             # noqa: BLE001
            return f"ERROR - {type(exc).__name__}: {exc}", False

    @staticmethod
    def _test_summary(report: TestReport) -> str:
        if not report.ran:
            return "No test command discovered in this project."
        head = f"exit {report.exit_code} in {report.duration:.1f}s - {'PASS' if report.ok else 'FAIL'}"
        body = report.tail(40) if not report.ok else report.tail(6)
        fails = "\n".join(f"- {f.render()}" for f in report.failures[:8])
        return f"{report.command}: {head}\n{fails}\n\n{body}".strip()

    def _run_command(self, command: str, timeout: int) -> str:
        command = command.strip()
        if not command:
            return "ERROR - empty command."
        reason = command_policy(command, self.cfg)
        if reason:
            return f"BLOCKED - {reason}"
        if not is_safe_command(command) and not self._approve("run_command", command):
            return "Approval denied; the command was not run."
        tool = Tool(kind="shell", command=_split_command(command), label=command)
        res = self.toolchain.run(tool, timeout=timeout)
        return f"exit {res.exit_code} in {res.duration:.1f}s\n{res.tail(60)}"

    def _approve(self, action: str, detail: str) -> bool:
        mode = self.cfg.require_approval
        if mode == "never":
            return True
        auto = {"read_file", "list_dir", "search_repo", "run_tests", "edit_file", "write_file"}
        if mode == "writes" and action in auto:
            return True
        if self.approve is None:
            self._blocked_reason = f"{action} needs a human decision and no approval hook is set"
            return False
        try:
            allowed = bool(self.approve(action, detail))
        except Exception:                                    # noqa: BLE001
            allowed = False
        if not allowed:
            self._blocked_reason = f"human declined {action} on {detail}"
        return allowed


def _wire_openai(messages: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Internal transcript -> OpenAI chat-completions wire shape."""
    out: List[Dict[str, Any]] = []
    for m in messages:
        if m.get("tool_calls"):
            out.append({
                "role": "assistant",
                "content": m.get("content") or None,
                "tool_calls": [{
                    "id": tc.get("id") or "call_0",
                    "type": "function",
                    "function": {"name": tc.get("name", ""),
                                 "arguments": json.dumps(tc.get("arguments") or {})},
                } for tc in m["tool_calls"]],
            })
            continue
        row: Dict[str, Any] = {"role": m.get("role", "user"), "content": m.get("content", "")}
        if m.get("tool_call_id"):
            row["tool_call_id"] = m["tool_call_id"]
        out.append(row)
    return out


def _split_command(command: str) -> List[str]:
    import shlex
    try:
        return shlex.split(command, posix=(os.name != "nt"))
    except ValueError:
        return command.split()


def _first_json(text: str) -> Optional[Dict[str, Any]]:
    """Pull the first balanced JSON object out of a model reply."""
    if not text:
        return None
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    for candidate in (cleaned, text):
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except Exception:                                    # noqa: BLE001
            pass
    depth, start = 0, -1
    in_str, esc = False, False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    data = json.loads(text[start:i + 1])
                    if isinstance(data, dict):
                        return data
                except Exception:                            # noqa: BLE001
                    pass
                start = -1
    return None


# ===========================================================================
# 12b. BACKGROUND MODE - run it quietly, report when it settles
# ===========================================================================

class BackgroundRun:
    """Run one coding task off the caller's thread.

    The UI keeps a handle to this and reads status(); a desktop app can hide its
    window and still be told when the work finished, stopped or failed. stop()
    reaches the harness immediately, so it lands mid-step rather than at the end.
    """

    def __init__(self, coder: "NOVACoder",
                 on_finish: Optional[Callable[["CodingResult"], None]] = None,
                 on_event: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        self.coder = coder
        self.on_finish = on_finish
        self.on_event = on_event
        self.task = ""
        self.result: Optional[CodingResult] = None
        self.error = ""
        self.state = "idle"
        self.started_at = 0.0
        self.finished_at = 0.0
        self._thread: Optional[threading.Thread] = None
        self._done = threading.Event()

    # -- control -----------------------------------------------------------
    def start(self, task: str) -> "BackgroundRun":
        if self.state == "running":
            raise HarnessError("A background run is already in progress.")
        self.task = str(task)
        self.state = "running"
        self.started_at = time.time()
        self.result = None
        self.error = ""
        self._done.clear()
        if self.on_event:
            self.coder.harness.on_event = self._fanout
        self._thread = threading.Thread(target=self._work, name="nova-coding-bg", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        """Stop now. The harness kills a running test command within a second."""
        if self.state == "running":
            self.state = "stopping"
            self.coder.harness.stop()

    def wait(self, timeout: Optional[float] = None) -> Optional[CodingResult]:
        self._done.wait(timeout)
        return self.result

    def status(self) -> Dict[str, Any]:
        events = list(self.coder.harness.events)
        return {
            "state": self.state,
            "task": self.task,
            "events": len(events),
            "stage": events[-1]["stage"] if events else "",
            "detail": events[-1].get("detail", "") if events else "",
            "target": events[-1].get("target", "") if events else "",
            "elapsed": ((self.finished_at or time.time()) - self.started_at) if self.started_at else 0.0,
            "steps": self.result.steps if self.result else 0,
            "changes": len(self.result.changes) if self.result else 0,
            "status": self.result.status if self.result else "",
            "error": self.error or (self.result.error if self.result else ""),
        }

    # -- internals ---------------------------------------------------------
    def _fanout(self, event: Dict[str, Any]) -> None:
        try:
            self.on_event(event)
        except Exception:                                    # noqa: BLE001
            pass

    def _work(self) -> None:
        try:
            self.result = self.coder.run(self.task)
        except Exception as exc:                             # noqa: BLE001
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            self.finished_at = time.time()
            if self.state == "stopping":
                self.state = "stopped"
            elif self.result is not None and self.result.status == "ok":
                self.state = "finished"
            else:
                self.state = "failed"
            self._done.set()
            if self.on_finish and self.result is not None:
                try:
                    self.on_finish(self.result)
                except Exception:                            # noqa: BLE001
                    pass


# ===========================================================================
# 13. THE DROP-IN INTERFACE - what the app calls
# ===========================================================================

class NOVACoder:
    """One object the app holds. Same discipline as the Nova core facades.

        coder = NOVACoder(repo="C:/Users/me/projects/NOVA")
        result = coder.run("Fix the failing test in tests/test_cart.py")
        result.status   -> ok | failed | blocked | unverified
        result.text     -> the change summary, tests included
        result.as_brain_result()  -> BrainResult-shaped dict for the workers

    Config overrides are plain keyword arguments: NOVACoder(repo=".", model="gpt-6-luna",
    max_steps=20, require_approval="never").
    """

    def __init__(self, repo: str | Path = ".", config: Optional[Config] = None,
                 on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
                 approve: Optional[Callable[[str, str], bool]] = None,
                 client: Optional[ModelClient] = None,
                 **overrides: Any) -> None:
        if config is None:
            config = Config()
        if overrides:
            known = {f.name for f in dataclasses.fields(Config)}
            unknown = set(overrides) - known
            if unknown:
                raise HarnessError(f"Unknown config option(s): {', '.join(sorted(unknown))}")
            config = dataclasses.replace(config, **overrides)
        self.config = config
        self.harness = CodingHarness(repo=repo, config=config, on_event=on_event,
                                     approve=approve, client=client)

    # -- the call the workers make ----------------------------------------
    def run(self, task: str) -> CodingResult:
        return self.harness.run(task)

    def plan(self, task: str) -> Plan:
        return self.harness.plan(task)

    def restore(self, checkpoint_id: str) -> str:
        """Undo a run: put every file back the way it was before it started."""
        return self.harness.restore(checkpoint_id)

    def doctor(self) -> str:
        return self.harness.doctor()

    def background(self, task: str,
                   on_finish: Optional[Callable[[CodingResult], None]] = None,
                   on_event: Optional[Callable[[Dict[str, Any]], None]] = None) -> "BackgroundRun":
        """Start the task quietly in the background and report when it settles."""
        return BackgroundRun(self, on_finish=on_finish, on_event=on_event).start(task)

    # -- convenience -------------------------------------------------------
    @property
    def root(self) -> Path:
        return self.harness.root

    def events(self) -> List[Dict[str, Any]]:
        return list(self.harness.events)

    def __repr__(self) -> str:
        return (f"NOVACoder(repo={str(self.root)!r}, provider={self.config.provider!r}, "
                f"model={self.config.model!r})")


def run_coding_task(repo: str | Path, task: str, **overrides: Any) -> CodingResult:
    """One-shot helper: build a coder, run the task, return the result."""
    return NOVACoder(repo=repo, **overrides).run(task)


# ===========================================================================
# 14. SELF-TEST - the loop, proved end to end, offline, no API key
# ===========================================================================

CART_BUG = '''"""Cart maths."""


def line_total(item):
    return item["price"]


def total(items):
    return sum(line_total(i) for i in items)
'''

CART_TEST = '''import unittest

from shop.cart import total


class CartTest(unittest.TestCase):
    def test_total_respects_quantity(self):
        items = [{"price": 10, "qty": 2}, {"price": 5, "qty": 4}]
        self.assertEqual(total(items), 40)

    def test_empty_cart(self):
        self.assertEqual(total([]), 0)
'''


class _Script:
    """A fake model that plays a fixed list of steps, so the loop can be proved offline."""

    def __init__(self, steps: Sequence[Any], goal: str = "make the tests pass") -> None:
        self.steps = list(steps)
        self.goal = goal
        self.i = 0
        self.seen: List[str] = []

    def __call__(self, messages: List[Dict[str, Any]]) -> Optional[Reply]:
        last = str((messages[-1] if messages else {}).get("content") or "")
        if "Baseline verification" in last or "produce a plan" in last:
            return Reply(text=json.dumps({"goal": self.goal,
                                          "steps": ["read the code", "fix it", "run the tests"],
                                          "files": ["shop/cart.py"], "risk": "reversible"}))
        self.seen.append(last[:120])
        step = self.steps[self.i] if self.i < len(self.steps) else {
            "action": "finish", "args": {"summary": "script exhausted"}}
        self.i += 1
        if isinstance(step, Reply):
            return step
        if isinstance(step, dict) and "tool_calls" in step:
            return Reply(text=step.get("text", ""), tool_calls=step["tool_calls"])
        return Reply(text=json.dumps(step))


def _have(executable: str) -> bool:
    """Is this tool on PATH? Used to skip a check the machine cannot run."""
    return shutil.which(executable) is not None


def _toolchain_missing(result: "CodingResult") -> bool:
    """True when the language toolchain simply is not installed on this machine.

    A missing npm, make or g++ is not a broken loop, so the selftest says so
    instead of failing. A toolchain that IS installed and still fails is a real
    failure and stays a failure.
    """
    for report in (result.tests_before, result.tests_after):
        if report is None:
            continue
        output = str(getattr(report, "output", "") or "")
        if report.exit_code in (126, 127) or "Command not available" in output:
            return True
        low = output.casefold()
        if "is not recognized as an internal or external command" in low:
            return True
        if "command not found" in low or "no such file or directory" in low:
            return True
    return False


def _fixture(root: Path, with_tests: bool = True) -> Path:
    (root / "shop").mkdir(parents=True, exist_ok=True)
    (root / "shop" / "__init__.py").write_text("", encoding="utf-8")
    (root / "shop" / "cart.py").write_text(CART_BUG, encoding="utf-8")
    if with_tests:
        (root / "tests").mkdir(parents=True, exist_ok=True)
        (root / "tests" / "test_cart.py").write_text(CART_TEST, encoding="utf-8")
    return root


def _coder(root: Path, script: _Script, **overrides: Any) -> NOVACoder:
    cfg = Config(provider="scripted", tool_mode="json", checkpoint=False,
                 verify_before_edit=True, max_steps=12)
    cfg = dataclasses.replace(cfg, **overrides) if overrides else cfg
    client = ModelClient(cfg)
    client.scripted_handlers.append(script)
    return NOVACoder(repo=root, config=cfg, client=client)


FIX_EDIT = {
    "action": "edit_file",
    "args": {
        "path": "shop/cart.py",
        "find": 'def line_total(item):\n    return item["price"]\n',
        "replace": 'def line_total(item):\n    return item["price"] * item.get("qty", 1)\n',
    },
}


def selftest(verbose: bool = True) -> int:
    """Runs the whole loop against real temp projects. No network, no API key."""
    results: List[Tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, bool(ok), detail))
        if verbose:
            print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n      {detail}"))

    workdir = Path(tempfile.mkdtemp(prefix="nova-coding-selftest-"))
    try:
        # ---- 1. the full loop: read, surgical edit, real tests, verified --
        proj = _fixture(workdir / "fix")
        script = _Script([{"action": "read_file", "args": {"path": "shop/cart.py"}}, FIX_EDIT])
        result = _coder(proj, script).run("Make the failing cart test pass")
        check("loop: fixes a real bug and reports ok", result.status == "ok",
              f"status={result.status} error={result.error}")
        check("loop: the test suite really passes afterwards",
              bool(result.tests_after and result.tests_after.ok),
              f"after={result.tests_after and result.tests_after.output[-200:]}")
        check("loop: the baseline really was failing",
              bool(result.tests_before and not result.tests_before.ok),
              "baseline was not red, so nothing was proved")
        check("loop: recorded the changed file",
              [c.path for c in result.changes] == ["shop/cart.py"],
              f"changes={[c.path for c in result.changes]}")
        check("loop: the fix landed in the file",
              "item.get(\"qty\", 1)" in (proj / "shop" / "cart.py").read_text(),
              "file content unchanged")
        check("loop: summary names the verification",
              "verified by the test suite" in result.text, result.text[:200])
        check("loop: brain-shaped dict for the workers",
              result.as_brain_result()["status"] == "ok")

        # ---- 2. a broken edit is caught at the edit, not at the end -------
        proj2 = _fixture(workdir / "syntax")
        broken = {"action": "edit_file", "args": {
            "path": "shop/cart.py",
            "find": 'return item["price"]',
            "replace": 'return item["price" * 2'}}
        script2 = _Script([{"action": "read_file", "args": {"path": "shop/cart.py"}},
                           broken, FIX_EDIT])
        result2 = _coder(proj2, script2).run("Fix the cart total")
        check("guard: a syntax-breaking edit is rejected", result2.status == "ok",
              f"status={result2.status} error={result2.error}")
        check("guard: the broken edit never touched the file",
              'return item["price" * 2' not in (proj2 / "shop" / "cart.py").read_text(),
              "the broken text is in the file")
        check("guard: rejection was reported to the model",
              any("EDIT REJECTED" in s for s in script2.seen), str(script2.seen[:3]))

        # ---- 2b. editing a file you never read is refused ------------------
        proj2b = _fixture(workdir / "blind")
        script2b = _Script([FIX_EDIT])
        result2b = _coder(proj2b, script2b).run("Fix the cart total")
        check("guard: an edit to a file never read is refused",
              result2b.status == "failed" and "READ FIRST" in " ".join(script2b.seen),
              f"status={result2b.status} seen={script2b.seen[:2]}")

        # ---- 3. claiming success without doing anything is refused --------
        proj3 = _fixture(workdir / "liar")
        liar = _Script([{"action": "finish", "args": {"summary": "all done, trust me"}}])
        result3 = _coder(proj3, liar).run("Fix the cart total")
        check("honesty: 'done' with no edits is a failure", result3.status == "failed",
              f"status={result3.status}")
        check("honesty: the reason says nothing changed",
              "no files were changed" in result3.error.lower(), result3.error[:200])

        # ---- 4. a change that does not fix the bug still reports failure --
        proj4 = _fixture(workdir / "noeffect")
        cosmetic = {"action": "edit_file", "args": {
            "path": "shop/cart.py", "find": '"""Cart maths."""',
            "replace": '"""Cart maths. Reviewed."""'}}
        script4 = _Script([{"action": "read_file", "args": {"path": "shop/cart.py"}},
                           cosmetic, {"action": "finish", "args": {"summary": "fixed"}}])
        result4 = _coder(proj4, script4).run("Fix the cart total")
        check("honesty: tests still failing means status failed", result4.status == "failed",
              f"status={result4.status}")
        check("honesty: the failing assertion is in the report",
              "test_total_respects_quantity" in (result4.tests_after.output if result4.tests_after else ""),
              (result4.tests_after.output[-300:] if result4.tests_after else "no output"))
        check("honesty: the summary shows the failure, not a tick",
              "NOT DONE" in result4.text, result4.text[:200])

        # ---- 5. no test command -> unverified, never ok -------------------
        proj5 = _fixture(workdir / "notests", with_tests=False)
        script5 = _Script([{"action": "read_file", "args": {"path": "shop/cart.py"}}, FIX_EDIT])
        result5 = _coder(proj5, script5).run("Fix the cart total")
        check("honesty: no test command means 'unverified'", result5.status == "unverified",
              f"status={result5.status} error={result5.error}")

        # ---- 6. native tool-call protocol works too ----------------------
        proj6 = _fixture(workdir / "native")
        native_edit = {"text": "Editing the total.", "tool_calls": [
            {"id": "call_1", "name": "edit_file", "arguments": FIX_EDIT["args"]}]}
        native_read = {"text": "Reading first.", "tool_calls": [
            {"id": "call_0", "name": "read_file", "arguments": {"path": "shop/cart.py"}}]}
        script6 = _Script([native_read, native_edit])
        result6 = _coder(proj6, script6, tool_mode="native").run("Fix the cart total")
        check("protocol: native tool_calls drive the same loop", result6.status == "ok",
              f"status={result6.status} error={result6.error}")

        # ---- 7. unit guards ---------------------------------------------
        try:
            norm_rel("../../etc/passwd")
            check("guard: path escape rejected", False, "no exception")
        except HarnessError:
            check("guard: path escape rejected", True)

        cfg = Config()
        check("guard: rm -rf refused", command_policy("rm -rf /", cfg) is not None)
        check("guard: pip install refused while offline",
              command_policy("pip install requests", cfg) is not None)
        check("guard: pytest allowed", command_policy("python -m pytest -q", cfg) is None)

        proj7 = _fixture(workdir / "ambig")
        engine = EditEngine(proj7, cfg, Validator(cfg))
        try:
            engine.replace("shop/cart.py", "return", "RETURN")
            check("guard: ambiguous match rejected", False, "no exception")
        except EditRejected as exc:
            check("guard: ambiguous match rejected", "times" in str(exc), str(exc)[:120])
        check("guard: file untouched after a rejected edit",
              "RETURN" not in (proj7 / "shop" / "cart.py").read_text())

        check("parse: JSON inside a fenced block",
              _first_json('```json\n{"action": "read_file", "args": {"path": "a.py"}}\n```')
              == {"action": "read_file", "args": {"path": "a.py"}})
        check("parse: JSON after prose",
              (_first_json('Sure. {"action": "finish", "args": {"summary": "ok"}} done') or {})
              .get("action") == "finish")
        check("syntax: python error located",
              "SyntaxError" in (Validator(cfg).check("x.py", "def f(:\n  pass\n") or ""))
        check("syntax: balanced file passes",
              Validator(cfg).check("x.py", "def f():\n    return 1\n") is None)
        check("syntax: broken JS caught by the balance check",
              Validator(cfg).check("x.js", "function f() { return 1;\n") is not None)

        # ---- 8. checkpoint + restore, on a real git repo ------------------
        proj8 = _fixture(workdir / "gitproj")
        git = shutil.which("git")
        if git:
            for cmd in (["init", "-q"], ["add", "-A"],
                        ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
                subprocess.run([git, *cmd], cwd=str(proj8), capture_output=True)
            coder8 = _coder(proj8, _Script([
                {"action": "read_file", "args": {"path": "shop/cart.py"}}, FIX_EDIT]),
                checkpoint=True)
            result8 = coder8.run("Fix the cart total")
            restored = False
            if result8.checkpoint:
                coder8.restore(result8.checkpoint)
                restored = 'return item["price"]\n' in (proj8 / "shop" / "cart.py").read_text()
            check("undo: checkpoint created and restore puts the file back", restored,
                  f"checkpoint={result8.checkpoint!r} status={result8.status}")
        else:
            check("undo: git not available, checkpoint test skipped", True)

        # ---- 9. doctor runs without a key --------------------------------
        doc = _coder(_fixture(workdir / "doc"), _Script([])).doctor()
        check("doctor: reports the toolchain", "test:" in doc and "model:" in doc, doc[:200])
        # ---- 10. JavaScript project: real npm/node toolchain -------------
        js = workdir / "js"
        (js / "src").mkdir(parents=True, exist_ok=True)
        (js / "tests").mkdir(parents=True, exist_ok=True)
        (js / "package.json").write_text(json.dumps({
            "name": "cart", "version": "1.0.0", "type": "module",
            "scripts": {"test": "node --test tests/cart.test.js"}}, indent=2), encoding="utf-8")
        (js / "src" / "cart.js").write_text(
            "export function total(items) {\n"
            "  return items.reduce((s, i) => s + i.price, 0);\n}\n", encoding="utf-8")
        (js / "tests" / "cart.test.js").write_text(
            'import test from "node:test";\n'
            'import assert from "node:assert/strict";\n'
            'import { total } from "../src/cart.js";\n\n'
            'test("total respects quantity", () => {\n'
            '  assert.equal(total([{ price: 10, qty: 2 }, { price: 5, qty: 4 }]), 40);\n'
            "});\n", encoding="utf-8")
        js_script = _Script([
            {"action": "read_file", "args": {"path": "src/cart.js"}},
            {"action": "edit_file", "args": {
                "path": "src/cart.js",
                "find": "return items.reduce((s, i) => s + i.price, 0);",
                "replace": "return items.reduce((s, i) => s + i.price * (i.qty ?? 1), 0);"}},
        ])
        coder_js = _coder(js, js_script, test_timeout=180)
        res_js = coder_js.run("Make the JavaScript cart test pass")
        _ = coder_js
        js_missing = not (_have("npm") and _have("node")) or _toolchain_missing(res_js)
        check("js: npm test discovered and the fix verified"
              + (" (skipped: npm/node not installed)" if js_missing else ""),
              res_js.status == "ok" or js_missing,
              f"status={res_js.status} error={res_js.error}")
        check("js: the edit is in the file",
              "(i.qty ?? 1)" in (js / "src" / "cart.js").read_text(encoding="utf-8"))
        check("js: doctor lists the npm test command", "npm test" in coder_js.doctor(),
              coder_js.doctor()[:400])

        # ---- 11. C++ project: make + the compiler as the checker ---------
        cpp = workdir / "cpp"
        (cpp / "src").mkdir(parents=True, exist_ok=True)
        (cpp / "src" / "main.cpp").write_text(
            "#include <iostream>\n\n"
            "double average(int a, int b) { return (a + b) / 2; }\n\n"
            "int main() {\n"
            "    double got = average(7, 2);\n"
            "    if (got < 4.49 || got > 4.51) {\n"
            "        std::cout << \"FAIL got \" << got << \"\\n\";\n"
            "        return 1;\n"
            "    }\n"
            "    std::cout << \"PASS\\n\";\n"
            "    return 0;\n"
            "}\n", encoding="utf-8")
        (cpp / "Makefile").write_text(
            "test: app\n\t./app\n\n"
            "app: src/main.cpp\n\tg++ -std=c++17 -O0 -o app src/main.cpp\n\n"
            ".PHONY: test\n", encoding="utf-8")
        cpp_script = _Script([
            {"action": "read_file", "args": {"path": "src/main.cpp"}},
            {"action": "edit_file", "args": {
                "path": "src/main.cpp",
                "find": "return (a + b) / 2;",
                "replace": "return (a + b) / 2.0;"}},
        ])
        coder_cpp = _coder(cpp, cpp_script, test_timeout=180)
        res_cpp = coder_cpp.run("Fix the average function")
        cpp_missing = not (_have("make") and _have("g++")) or _toolchain_missing(res_cpp)
        check("cpp: make test discovered and the fix verified"
              + (" (skipped: make/g++ not installed)" if cpp_missing else ""),
              res_cpp.status == "ok" or cpp_missing,
              f"status={res_cpp.status} error={res_cpp.error} "
              f"refused={getattr(coder_cpp.harness.engine, 'refused', [])[:3]} "
              f"baseline={str(getattr(res_cpp.tests_before, 'output', ''))[-240:]!r} "
              f"changed={[c.path for c in res_cpp.changes]}")

        # ---- 12. spinning on the same failure stops, and escalates -------
        proj12 = _fixture(workdir / "stuck")
        cosmetic_steps = [{"action": "read_file", "args": {"path": "shop/cart.py"}}]
        for i in range(4):
            cosmetic_steps.append({"action": "edit_file", "args": {
                "path": "shop/cart.py",
                "find": "    return sum(line_total(i) for i in items)\n",
                "replace": f"    return sum(line_total(i) for i in items)\n# attempt {i}\n"}})
        script12 = _Script(cosmetic_steps)
        res12 = _coder(proj12, script12, escalate_model="a-stronger-model").run("Fix the cart total")
        check("loop: repeated identical failure stops the run", res12.status == "failed",
              f"status={res12.status}")
        check("loop: it says it stopped instead of spinning",
              "repeated" in res12.error.lower(), res12.error[:200])
        check("loop: it escalated the model before giving up",
              any(e["stage"] == "escalate" for e in res12.events),
              str([e["stage"] for e in res12.events]))

        # ---- 13. two bugs: the loop reads the next failure and iterates --
        multi = workdir / "multi"
        (multi / "shop").mkdir(parents=True, exist_ok=True)
        (multi / "tests").mkdir(parents=True, exist_ok=True)
        (multi / "shop" / "__init__.py").write_text("", encoding="utf-8")
        (multi / "shop" / "cart.py").write_text(CART_BUG, encoding="utf-8")
        (multi / "shop" / "tax.py").write_text(
            '"""Tax."""\n\n\ndef tax(subtotal, rate):\n    return subtotal\n', encoding="utf-8")
        (multi / "tests" / "test_cart.py").write_text(CART_TEST, encoding="utf-8")
        (multi / "tests" / "test_tax.py").write_text(
            "import unittest\n\nfrom shop.tax import tax\n\n\n"
            "class TaxTest(unittest.TestCase):\n"
            "    def test_tax_amount(self):\n"
            "        self.assertEqual(tax(100, 0.18), 18)\n", encoding="utf-8")
        multi_script = _Script([
            {"action": "read_file", "args": {"path": "shop/cart.py"}},
            FIX_EDIT,
            {"action": "read_file", "args": {"path": "shop/tax.py"}},
            {"action": "edit_file", "args": {
                "path": "shop/tax.py", "find": "    return subtotal\n",
                "replace": "    return subtotal * rate\n"}},
        ])
        res_multi = _coder(multi, multi_script).run("Make the whole suite pass")
        check("loop: a second, different failure is found and fixed in the same run",
              res_multi.status == "ok", f"status={res_multi.status} error={res_multi.error}")
        check("loop: both files changed", len(res_multi.changes) == 2,
              str([c.path for c in res_multi.changes]))
        states = [e["detail"] for e in res_multi.events if e["stage"] == "tests"]
        check("loop: the suite failed in the middle and passed at the end",
              any("FAIL" in d for d in states) and any("PASS" in d for d in states), str(states))

        # ---- 14. provider wire formats: request shape and response parse --
        saved = {k: os.environ.get(k) for k in
                 ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GROQ_API_KEY")}
        try:
            os.environ["OPENAI_API_KEY"] = "test-key"
            os.environ["ANTHROPIC_API_KEY"] = "test-key"
            os.environ["GROQ_API_KEY"] = "test-key"

            chat = ModelClient(Config(provider="openai"))
            chat._post = lambda url, payload, headers: {
                "choices": [{"message": {"content": "reading it",
                                         "tool_calls": [{"id": "c1", "function": {
                                             "name": "read_file",
                                             "arguments": '{"path": "a.py"}'}}]}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
            r_chat = chat.complete([{"role": "user", "content": "go"}], tools=TOOLS)
            check("wire: OpenAI chat parses text and a tool call",
                  r_chat.text == "reading it"
                  and r_chat.tool_calls[0]["name"] == "read_file"
                  and r_chat.tool_calls[0]["arguments"] == {"path": "a.py"},
                  str(r_chat.tool_calls))

            captured: Dict[str, Any] = {}
            chat2 = ModelClient(Config(provider="openai"))

            def capture(url: str, payload: Dict[str, Any], headers: Dict[str, str]) -> Dict[str, Any]:
                captured.update(url=url, payload=payload, headers=headers)
                return {"choices": [{"message": {"content": "ok"}}]}

            chat2._post = capture
            chat2.complete([
                {"role": "system", "content": "s"},
                {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "c1", "name": "read_file", "arguments": {"path": "a.py"}}]},
                {"role": "tool", "tool_call_id": "c1", "name": "read_file", "content": "body"},
            ], tools=TOOLS)
            sent = captured["payload"]
            check("wire: OpenAI request carries the tool schema",
                  sent["tools"][0]["type"] == "function"
                  and sent["tools"][0]["function"]["name"] == "list_dir",
                  str(sent.get("tools"))[:120])
            check("wire: OpenAI request replays tool calls and tool results",
                  sent["messages"][1]["tool_calls"][0]["function"]["name"] == "read_file"
                  and sent["messages"][2]["tool_call_id"] == "c1",
                  str(sent["messages"])[:200])

            resp = ModelClient(dataclasses.replace(Config(provider="openai"), api_style="responses"))
            resp._post = lambda url, payload, headers: {
                "output": [{"type": "message",
                            "content": [{"type": "output_text", "text": "done"}]},
                           {"type": "function_call", "call_id": "f1", "name": "run_tests",
                            "arguments": "{}"}],
                "usage": {"input_tokens": 3, "output_tokens": 2}}
            r_resp = resp.complete([{"role": "system", "content": "s"},
                                    {"role": "user", "content": "u"}], tools=TOOLS)
            check("wire: OpenAI responses API parses text and function_call",
                  r_resp.text == "done" and r_resp.tool_calls[0]["name"] == "run_tests",
                  str(r_resp.raw)[:200])

            ant = ModelClient(Config(provider="anthropic"))
            ant._post = lambda url, payload, headers: {
                "content": [{"type": "text", "text": "looking"},
                            {"type": "tool_use", "id": "t1", "name": "edit_file",
                             "input": {"path": "a.py", "find": "x", "replace": "y"}}],
                "usage": {"input_tokens": 1, "output_tokens": 2}}
            r_ant = ant.complete([{"role": "user", "content": "u"}], tools=TOOLS)
            check("wire: Anthropic parses text and tool_use",
                  r_ant.text == "looking"
                  and r_ant.tool_calls[0]["arguments"]["path"] == "a.py",
                  str(r_ant.tool_calls))
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    if verbose:
        print(f"\n{passed}/{total} checks passed")
        if passed != total:
            print("\nFailed checks:")
            for name, ok, detail in results:
                if not ok:
                    print(f"  - {name}\n    {detail}")
    return 0 if passed == total else 1


# ===========================================================================
# 15. CLI
# ===========================================================================

def _interactive_approve(action: str, detail: str) -> bool:
    try:
        answer = input(f"\n[nova] approve {action}: {detail}? [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="nova_coding",
        description="NOVA's coding harness: map, plan, edit surgically, verify, report honestly.")
    parser.add_argument("task", nargs="*", help="What to do, in plain English.")
    parser.add_argument("--repo", default=".", help="Project root (default: current directory).")
    parser.add_argument("--model", default=None, help="Override the model name.")
    parser.add_argument("--provider", default=None, choices=["openai", "anthropic", "scripted"])
    parser.add_argument("--base-url", default=None,
                        help="OpenAI-compatible base URL (default: Groq's free endpoint).")
    parser.add_argument("--api-key-env", default=None,
                        help="Environment variable holding the key (default: GROQ_API_KEY).")
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--plan-only", action="store_true", help="Print the plan, change nothing.")
    parser.add_argument("--yes", action="store_true", help="Skip approval prompts.")
    parser.add_argument("--allow-network", action="store_true", help="Permit network commands.")
    parser.add_argument("--json", action="store_true", help="Machine-readable result.")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--selftest", action="store_true", help="Offline end-to-end proof.")
    parser.add_argument("--doctor", action="store_true", help="Check this machine's toolchain.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.selftest:
        return selftest(verbose=True)

    overrides: Dict[str, Any] = {}
    if args.model:
        overrides["model"] = args.model
    if args.base_url:
        overrides["base_url"] = args.base_url
    if args.api_key_env:
        overrides["api_key_env"] = args.api_key_env
    if args.provider:
        overrides["provider"] = args.provider
        if args.provider == "anthropic":
            overrides["api_key_env"] = "ANTHROPIC_API_KEY"
    if args.max_steps:
        overrides["max_steps"] = args.max_steps
    if args.allow_network:
        overrides["allow_network"] = True
    if args.yes:
        overrides["require_approval"] = "never"
    if args.verbose:
        overrides["verbose"] = True

    coder = NOVACoder(repo=args.repo, approve=None if args.yes else _interactive_approve,
                      **overrides)

    if args.doctor:
        print(coder.doctor())
        return 0

    task = " ".join(args.task).strip()
    if not task:
        parser.error("Give a task, or use --selftest / --doctor.")

    if args.plan_only:
        try:
            print(coder.plan(task).render())
        except HarnessError as exc:
            print(f"Cannot plan: {exc}", file=sys.stderr)
            return 2
        return 0

    result = coder.run(task)
    if args.json:
        print(json.dumps({"status": result.status, "text": result.text,
                          "error": result.error, "steps": result.steps,
                          "changes": [dataclasses.asdict(c) for c in result.changes],
                          "checkpoint": result.checkpoint}, indent=2))
    else:
        print(result.text)
    return 0 if result.status == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
