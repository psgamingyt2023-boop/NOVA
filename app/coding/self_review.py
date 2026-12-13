"""Read your own diff like a reviewer before saying "done".

Tests prove what they were written to prove. This looks for the things a green
suite does not catch: a debug print left in, an exception swallowed, a secret in
the source, a signature changed while its callers stayed the same, a test
skipped to make the run pass.

Two rules keep it honest:

  * every finding quotes a line that is actually in the diff, so it cannot
    invent work;
  * a finding says what is wrong and where, and never claims a fix happened.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence

from app.coding.code_graph import Graph, names_in

DEBUG_CALLS = re.compile(r"(?:^|[^\w.])(print|console\.log|console\.debug|dbg!|var_dump|System\.out\.println)\s*\(")
BARE_EXCEPT = re.compile(r"^\s*except\s*:\s*$")
SWALLOW = re.compile(r"^\s*(?:except[^:]*:\s*pass|catch\s*\([^)]*\)\s*\{\s*\}|catch\s*\{\s*\})\s*$")
TODO = re.compile(r"(?:#|//|/\*)\s*(TODO|FIXME|XXX)\b", re.IGNORECASE)
BREAKPOINT = re.compile(r"\b(breakpoint\(\)|pdb\.set_trace\(\)|debugger;)\b")
SECRET = re.compile(
    r"(?:api[_-]?key|secret|token|password|passwd|private[_-]?key)\s*[:=]\s*['\"][^'\"]{8,}['\"]",
    re.IGNORECASE,
)
SKIPPED_TEST = re.compile(r"(pytest\.mark\.skip|@unittest\.skip|\.skip\()")
COMMENTED_CODE = re.compile(r"^\s*(?:#|//)\s*(?:def |class |return |if |for |while |import |from )")
DEF_LINE = re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\((.*)\)")
FUNC_LINE = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\((.*)\)")

SEVERITY_ORDER = {"fix": 0, "note": 1}


@dataclass(frozen=True)
class Finding:
    severity: str        # fix | note
    rule: str
    file: str
    line: int            # line in the new file, or 0 when it is a removal
    message: str
    evidence: str        # the exact diff line, without its marker

    def render(self) -> str:
        where = self.file + ((":" + str(self.line)) if self.line else "")
        return "[%s] %s %s\n    %s" % (self.severity, where, self.message,
                                      self.evidence.strip()[:160])


@dataclass
class Review:
    findings: List[Finding]

    @property
    def fixes(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == "fix"]

    @property
    def notes(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == "note"]

    @property
    def clean(self) -> bool:
        return not self.findings

    def render(self, limit: int = 12) -> str:
        if self.clean:
            return "Self-review: nothing to report."
        ordered = sorted(self.findings, key=lambda f: SEVERITY_ORDER.get(f.severity, 9))[:limit]
        head = ("Self-review: %d thing(s) to look at, %d before calling it done"
                % (len(self.findings), len(self.fixes)))
        return head + "\n" + "\n".join(f.render() for f in ordered)

    def one_line(self) -> str:
        if self.clean:
            return "Self-review: clean."
        return "Self-review: %d fix, %d note." % (len(self.fixes), len(self.notes))


def _added_and_removed(diff: str) -> Iterable[tuple]:
    """Yield (file, new_line_number, marker, text) for every diff line."""
    current = ""
    new_line = 0
    for raw in str(diff or "").splitlines():
        if raw.startswith("+++ b/"):
            current = raw[6:].strip()
            continue
        if raw.startswith("--- "):
            continue
        if raw.startswith("@@"):
            match = re.search(r"\+(\d+)", raw)
            new_line = int(match.group(1)) if match else 0
            continue
        if raw.startswith("+"):
            yield current, new_line, "+", raw[1:]
            new_line += 1
        elif raw.startswith("-"):
            yield current, 0, "-", raw[1:]
        elif raw.startswith(" "):
            new_line += 1


def review_diff(diff: str, graph: Optional[Graph] = None,
                touched_files: Sequence[str] = ()) -> Review:
    """Find the things a passing test suite will not tell you about."""
    findings: List[Finding] = []
    touched = {str(path) for path in touched_files}
    removed_defs: dict = {}
    added_defs: dict = {}
    added_text: List[str] = []

    previous_added = ""
    for file, line, marker, text in _added_and_removed(diff):
        if not file:
            continue
        stripped = text.strip()
        if not stripped:
            continue
        if marker == "+":
            added_text.append(text)
            # A swallowed error usually spans two lines: the except, then pass.
            if stripped in ("pass", "return None", "return") and re.match(
                r"^\s*(except|catch)\b", previous_added
            ):
                findings.append(Finding(
                    "fix", "swallowed-error", file, line,
                    "this error is swallowed, so a failure will look like success",
                    previous_added.strip() + " / " + stripped,
                ))
            previous_added = text
            if DEBUG_CALLS.search(text) and "test" not in file.casefold():
                findings.append(Finding("note", "debug-output", file, line,
                                        "looks like debug output left in the code", text))
            if BARE_EXCEPT.match(text):
                findings.append(Finding("fix", "bare-except", file, line,
                                        "a bare except hides every error, including the ones you want", text))
            if SWALLOW.match(text) and stripped != "pass":
                findings.append(Finding("fix", "swallowed-error", file, line,
                                        "this error is swallowed, so a failure will look like success", text))
            if TODO.search(text):
                findings.append(Finding("note", "todo", file, line,
                                        "a TODO is going in with this change", text))
            if BREAKPOINT.search(text):
                findings.append(Finding("fix", "breakpoint", file, line,
                                        "a debugger breakpoint would stop the app for him", text))
            if SECRET.search(text):
                findings.append(Finding("fix", "secret", file, line,
                                        "this looks like a credential written into the source", text))
            if SKIPPED_TEST.search(text) and "test" in file.casefold():
                findings.append(Finding("fix", "skipped-test", file, line,
                                        "a test is being skipped, which hides a failure instead of fixing it", text))
            if COMMENTED_CODE.match(text):
                findings.append(Finding("note", "commented-code", file, line,
                                        "commented-out code is going in", text))
            for pattern in (DEF_LINE, FUNC_LINE):
                match = pattern.match(text)
                if match:
                    added_defs[match.group(1)] = (file, line, match.group(2), text)
        else:
            for pattern in (DEF_LINE, FUNC_LINE):
                match = pattern.match(text)
                if match:
                    removed_defs[match.group(1)] = (file, match.group(2))

    # A changed signature is only a finding when its callers were not touched.
    for name, (file, line, params, raw) in added_defs.items():
        old = removed_defs.get(name)
        if not old or _normalise_params(old[1]) == _normalise_params(params):
            continue
        caller_files = set()
        if graph is not None:
            caller_files = {symbol.file for symbol in graph.callers_of(name)}
        untouched = sorted(caller_files - touched)
        if untouched:
            findings.append(Finding(
                "fix", "signature-change", file, line,
                "the signature of %s changed and these callers were not updated: %s"
                % (name, ", ".join(untouched[:4])),
                raw,
            ))

    # A new public function no test mentions is worth one note, not a demand.
    test_text = " ".join(
        text for _f, _l, _m, text in _added_and_removed(diff) if "test" in _f.casefold()
    )
    for name, (file, line, _params, raw) in added_defs.items():
        if name.startswith("_") or "test" in file.casefold():
            continue
        if name not in test_text:
            findings.append(Finding(
                "note", "untested", file, line,
                "%s is new and no test in this change mentions it" % name,
                raw,
            ))

    seen = set()
    unique: List[Finding] = []
    for finding in findings:
        marker = (finding.rule, finding.file, finding.line, finding.evidence)
        if marker in seen:
            continue
        seen.add(marker)
        unique.append(finding)
    return Review(unique)


def _normalise_params(params: str) -> str:
    """Compare shapes, not names: (a, b=1) and (x, y=2) are the same contract."""
    parts = []
    for piece in str(params or "").split(","):
        piece = piece.strip()
        if not piece:
            continue
        if piece.startswith("*"):
            parts.append(piece[:1])
            continue
        parts.append("=" if "=" in piece else "_")
    return ",".join(parts)


def names_touched(diff: str) -> List[str]:
    """The identifiers a diff changes, for a graph lookup."""
    return names_in("\n".join(text for _f, _l, marker, text in _added_and_removed(diff)
                             if marker == "+"))
