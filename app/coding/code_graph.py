"""Who calls what, so an edit knows what it is about to break.

A file list is not understanding. This module reads the project and builds the
two things a planner actually needs: where each symbol is defined, and which
symbols call it. That turns "change validate_token" into "change validate_token,
and these four callers in three files will feel it".

It is deliberately conservative. Python is parsed with `ast`, so its picture is
exact for imports, definitions and calls by name. Other languages are scanned
with a small pattern reader that finds definitions, imports and call sites but
cannot resolve methods on an object; it says so in its own confidence field
rather than pretending.

Nothing here writes to the project. The graph is cached in
`.nova/graph.json`, keyed by the size and mtime of every file it read.
"""
from __future__ import annotations

import ast
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

CACHE_DIR = ".nova"
CACHE_FILE = "graph.json"
MAX_FILES = 4000
MAX_BYTES_PER_FILE = 400_000

PYTHON = "python"
JS_LIKE = {"javascript", "typescript", "jsx", "tsx"}
CODE_SUFFIXES = {
    ".py": PYTHON,
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "jsx",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".go": "go",
    ".rs": "rust",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".hpp": "cpp",
    ".java": "java",
}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build",
             ".pytest_cache", ".mypy_cache", "target", "vendor", ".nova"}


def language_of(path: str) -> Optional[str]:
    return CODE_SUFFIXES.get(Path(path).suffix.lower())


@dataclass
class Symbol:
    name: str
    file: str
    line: int
    kind: str                 # function | method | class | const
    qualified: str = ""

    @property
    def key(self) -> str:
        return self.qualified or self.name


@dataclass
class Graph:
    root: str = ""
    symbols: Dict[str, List[Symbol]] = field(default_factory=dict)   # name -> definitions
    calls: Dict[str, Set[str]] = field(default_factory=dict)         # caller key -> callee names
    imports: Dict[str, List[str]] = field(default_factory=dict)      # file -> modules
    imported_by: Dict[str, List[str]] = field(default_factory=dict)
    unresolved: List[str] = field(default_factory=list)
    files: List[str] = field(default_factory=list)
    exact: bool = True
    built_at: float = 0.0

    # -- lookups -----------------------------------------------------------
    def definitions(self, name: str) -> List[Symbol]:
        return list(self.symbols.get(name, []))

    def callers_of(self, name: str) -> List[Symbol]:
        """Every definition that mentions `name` as a call."""
        out: List[Symbol] = []
        seen: Set[Tuple[str, int]] = set()
        for key, callees in self.calls.items():
            if name not in callees:
                continue
            for symbol in self.symbols.get(key, []):
                marker = (symbol.file, symbol.line)
                if marker not in seen:
                    seen.add(marker)
                    out.append(symbol)
        return out

    def impact(self, name: str, depth: int = 3) -> Dict[str, Any]:
        """Everything that would feel a change to `name`, up to `depth` hops."""
        definitions = self.definitions(name)
        frontier = {name}
        seen: Set[str] = {name}
        levels: List[List[str]] = []
        for _ in range(max(1, depth)):
            nxt: Set[str] = set()
            for symbol in frontier:
                for caller in self.callers_of(symbol):
                    key = caller.key
                    if key in seen:
                        continue
                    seen.add(key)
                    nxt.add(key)
            if not nxt:
                break
            levels.append(sorted(nxt))
            frontier = nxt
        affected_files = sorted({s.file for s in definitions}
                                | {s.file for level in levels
                                   for key in level for s in self.symbols.get(key, [])})
        return {
            "symbol": name,
            "defined_in": [{"file": s.file, "line": s.line, "kind": s.kind} for s in definitions],
            "callers": [s.key for s in self.callers_of(name)],
            "levels": levels,
            "files": affected_files,
            "exact": self.exact,
        }

    def breaking(self, names: Sequence[str], depth: int = 3) -> List[Dict[str, Any]]:
        out = []
        for name in dict.fromkeys(names):
            info = self.impact(name, depth=depth)
            if info["defined_in"] or info["callers"]:
                out.append(info)
        return out

    def render(self, names: Sequence[str] = (), budget: int = 1800) -> str:
        """A short, readable block for the planner, not a data dump."""
        lines: List[str] = []
        for info in self.breaking(names):
            where = ", ".join(f"{d['file']}:{d['line']}" for d in info["defined_in"]) or "not found"
            lines.append(f"- {info['symbol']} defined in {where}")
            if info["callers"]:
                lines.append("  called by: " + ", ".join(info["callers"][:12]))
            if info["levels"]:
                far = [key for level in info["levels"][1:] for key in level][:12]
                if far:
                    lines.append("  and indirectly by: " + ", ".join(far))
            if info["files"]:
                lines.append("  files that feel it: " + ", ".join(info["files"][:12]))
        if not lines:
            return ""
        header = "Code graph" + ("" if self.exact else " (patterns only, methods unresolved)")
        return header + ":\n" + "\n".join(lines)[:budget]

    # -- persistence -------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "root": self.root,
            "files": self.files,
            "exact": self.exact,
            "built_at": self.built_at,
            "imports": self.imports,
            "imported_by": self.imported_by,
            "symbols": {
                name: [{"name": s.name, "file": s.file, "line": s.line,
                        "kind": s.kind, "qualified": s.qualified}
                       for s in items]
                for name, items in self.symbols.items()
            },
            "calls": {key: sorted(value) for key, value in self.calls.items()},
            "unresolved": self.unresolved[:200],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Graph":
        graph = cls(root=data.get("root", ""))
        graph.files = list(data.get("files", []))
        graph.exact = bool(data.get("exact", True))
        graph.built_at = float(data.get("built_at", 0.0))
        graph.imports = {k: list(v) for k, v in (data.get("imports") or {}).items()}
        graph.imported_by = {k: list(v) for k, v in (data.get("imported_by") or {}).items()}
        graph.symbols = {
            name: [Symbol(**item) for item in items]
            for name, items in (data.get("symbols") or {}).items()
        }
        graph.calls = {k: set(v) for k, v in (data.get("calls") or {}).items()}
        graph.unresolved = list(data.get("unresolved", []))
        return graph


# -- python ------------------------------------------------------------------

def _python_file(root: Path, rel: str) -> Tuple[List[Symbol], Set[str], List[str], List[str]]:
    """Definitions, called names, imported modules, and unresolved guesses."""
    source = (root / rel).read_text(encoding="utf-8", errors="replace")[:MAX_BYTES_PER_FILE]
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [], set(), [], [f"{rel}: could not be parsed"]
    symbols: List[Symbol] = []
    calls: Set[str] = set()
    imports: List[str] = []

    def visit(node: ast.AST, prefix: str = "") -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualified = f"{prefix}{child.name}"
                kind = "method" if prefix else "function"
                symbols.append(Symbol(child.name, rel, child.lineno, kind, qualified))
                visit(child, qualified + ".")
            elif isinstance(child, ast.ClassDef):
                qualified = f"{prefix}{child.name}"
                symbols.append(Symbol(child.name, rel, child.lineno, "class", qualified))
                visit(child, qualified + ".")
            else:
                visit(child, prefix)

    visit(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                calls.add(func.id)
            elif isinstance(func, ast.Attribute):
                calls.add(func.attr)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                imports.append((module + "." + alias.name).strip("."))
    return symbols, calls, imports, []


# -- other languages ---------------------------------------------------------

_DEF_PATTERNS = (
    ("function", re.compile(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(")),
    ("function", re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(")),
    ("class", re.compile(r"\bclass\s+([A-Za-z_$][\w$]*)\b")),
    ("function", re.compile(r"\bfunc\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\(")),
    ("function", re.compile(r"\bfn\s+([A-Za-z_]\w*)\s*\(")),
    ("function", re.compile(r"^[A-Za-z_][\w:<>,\s\*&]*\s+([A-Za-z_]\w*)\s*\([^;]*\)\s*\{", re.M)),
)
_IMPORT_PATTERNS = (
    re.compile(r"""\bfrom\s+['"]([^'"]+)['"]"""),
    re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)"""),
    re.compile(r"""\bimport\s+['"]([^'"]+)['"]"""),
    re.compile(r"^\s*(?:import|use|#include)\s+([\w:./\\]+)", re.M),
)


def _pattern_file(root: Path, rel: str) -> Tuple[List[Symbol], Set[str], List[str], List[str]]:
    text = (root / rel).read_text(encoding="utf-8", errors="replace")[:MAX_BYTES_PER_FILE]
    symbols: List[Symbol] = []
    calls: Set[str] = set()
    imports: List[str] = []
    for kind, pattern in _DEF_PATTERNS:
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            symbols.append(Symbol(match.group(1), rel, line, kind, match.group(1)))
    for pattern in _IMPORT_PATTERNS:
        imports.extend(match.group(1) for match in pattern.finditer(text))
    for match in re.finditer(r"\b([A-Za-z_$][\w$]*)\s*\(", text):
        calls.add(match.group(1))
    return symbols, calls, imports, []


# -- building ----------------------------------------------------------------

def _walk(root: Path, limit: int = MAX_FILES) -> List[str]:
    found: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            rel = str(Path(dirpath, name).relative_to(root)).replace(os.sep, "/")
            if language_of(rel) is None:
                continue
            found.append(rel)
            if len(found) >= limit:
                return found
    return found


def _fingerprint(root: Path, files: Sequence[str]) -> str:
    parts = []
    for rel in files:
        try:
            stat = (root / rel).stat()
        except OSError:
            continue
        parts.append(f"{rel}:{stat.st_size}:{int(stat.st_mtime)}")
    return str(hash("\n".join(parts)))


def build_graph(root: str | Path, files: Optional[Sequence[str]] = None,
                use_cache: bool = True) -> Graph:
    """Read the project once and return the symbol and call graph."""
    root_path = Path(root)
    rel_files = list(files) if files is not None else _walk(root_path)
    rel_files = [f for f in rel_files if language_of(f)]

    cache_path = root_path / CACHE_DIR / CACHE_FILE
    fingerprint = _fingerprint(root_path, rel_files)
    if use_cache:
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if cached.get("fingerprint") == fingerprint:
                graph = Graph.from_dict(cached["graph"])
                return graph
        except (OSError, ValueError, KeyError, TypeError):
            pass

    graph = Graph(root=str(root_path), files=rel_files, built_at=time.time())
    any_pattern_only = False
    for rel in rel_files:
        lang = language_of(rel)
        try:
            if lang == PYTHON:
                symbols, calls, imports, unresolved = _python_file(root_path, rel)
            else:
                any_pattern_only = True
                symbols, calls, imports, unresolved = _pattern_file(root_path, rel)
        except OSError:
            graph.unresolved.append(f"{rel}: could not be read")
            continue
        for symbol in symbols:
            graph.symbols.setdefault(symbol.name, []).append(symbol)
            if symbol.qualified and symbol.qualified != symbol.name:
                graph.symbols.setdefault(symbol.qualified, []).append(symbol)
        if calls:
            graph.calls[rel] = set(calls)
        graph.imports[rel] = sorted(set(imports))
        graph.unresolved.extend(unresolved)

    # Attribute each call set to the definitions that live in that file, so a
    # caller is reported as a function, not as a filename.
    per_file: Dict[str, List[Symbol]] = {}
    for items in graph.symbols.values():
        for symbol in items:
            per_file.setdefault(symbol.file, []).append(symbol)
    calls_by_symbol: Dict[str, Set[str]] = {}
    for rel, callees in graph.calls.items():
        for symbol in per_file.get(rel, []):
            calls_by_symbol.setdefault(symbol.key, set()).update(callees)
    graph.calls = calls_by_symbol

    for rel, modules in graph.imports.items():
        for module in modules:
            graph.imported_by.setdefault(module, []).append(rel)
    graph.exact = not any_pattern_only

    if use_cache:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps({
                "fingerprint": fingerprint,
                "graph": graph.to_dict(),
            }), encoding="utf-8")
        except OSError:
            pass
    return graph


def names_in(text: str) -> List[str]:
    """Identifiers worth looking up: the names a task or a diff mentions."""
    return sorted({match.group(0) for match in re.finditer(r"\b[A-Za-z_][\w]{2,}\b", str(text))})
