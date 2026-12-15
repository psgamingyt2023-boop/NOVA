"""The file tools a plan is allowed to use, and nothing wider.

A planner may only name tools from a real list, so the list has to exist before
the planning does. These are deliberately small and each one is checkable:

  list_folder   read a folder's contents
  search_files  find files by name under one folder
  make_folder   create one folder (reversible, the run says what it made)
  move_file     move one file, never overwriting an existing file
  copy_file     copy one file, never overwriting an existing file

Every path is resolved and must stay inside the user's home directory. Moving or
copying onto an existing file is refused rather than overwritten, so a plan
cannot quietly destroy something; the runner asks first for anything that
touches a file that already exists.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, Mapping

from app.brain.contracts import Risk, ToolSpec


class FileToolError(Exception):
    """A file tool refused the job, with a reason a person can act on."""


def home_root() -> Path:
    return Path.home().resolve()


def resolve_inside_home(raw: str) -> Path:
    """A path under the user's home, or a refusal. No traversal, no other drives."""
    text = str(raw or "").strip()
    if not text:
        raise FileToolError("No path was given.")
    candidate = Path(os.path.expandvars(os.path.expanduser(text)))
    if not candidate.is_absolute():
        candidate = home_root() / candidate
    resolved = candidate.resolve()
    root = home_root()
    try:
        resolved.relative_to(root)
    except ValueError:
        raise FileToolError(
            "NOVA only works inside your home folder, and %s is outside it." % text)
    return resolved


def _validate_folder(args: Mapping[str, Any]) -> Mapping[str, Any]:
    resolve_inside_home(args.get("path", ""))
    return {"path": str(args.get("path", "")).strip()}


def _validate_search(args: Mapping[str, Any]) -> Mapping[str, Any]:
    resolve_inside_home(args.get("path", ""))
    pattern = str(args.get("pattern", "")).strip()
    if not pattern:
        raise FileToolError("A search needs a pattern, such as *.pdf.")
    return {"path": str(args.get("path", "")).strip(), "pattern": pattern[:120]}


def _validate_make_folder(args: Mapping[str, Any]) -> Mapping[str, Any]:
    resolve_inside_home(args.get("path", ""))
    return {"path": str(args.get("path", "")).strip()}


def _validate_two_paths(args: Mapping[str, Any]) -> Mapping[str, Any]:
    resolve_inside_home(args.get("source", ""))
    resolve_inside_home(args.get("destination", ""))
    return {"source": str(args.get("source", "")).strip(),
            "destination": str(args.get("destination", "")).strip()}


def _list_folder(path: str) -> str:
    folder = resolve_inside_home(path)
    if not folder.is_dir():
        raise FileToolError("%s is not a folder." % path)
    names = []
    for entry in sorted(folder.iterdir(), key=lambda item: item.name.casefold()):
        names.append(entry.name + ("/" if entry.is_dir() else ""))
        if len(names) >= 200:
            names.append("... more files not listed")
            break
    return ("%d entries in %s: " % (len(names), path)) + ", ".join(names)


def _search_files(path: str, pattern: str) -> str:
    folder = resolve_inside_home(path)
    if not folder.is_dir():
        raise FileToolError("%s is not a folder." % path)
    found = []
    for candidate in folder.rglob(pattern):
        if candidate.is_file():
            found.append(str(candidate.relative_to(home_root())))
        if len(found) >= 50:
            break
    if not found:
        return "No file matched %s under %s." % (pattern, path)
    return "%d match(es): " % len(found) + ", ".join(found)


def _make_folder(path: str) -> str:
    folder = resolve_inside_home(path)
    if folder.exists():
        raise FileToolError("%s already exists, so nothing was created." % path)
    folder.mkdir(parents=True)
    return "Created " + str(folder.relative_to(home_root()))


def _move_file(source: str, destination: str) -> str:
    origin = resolve_inside_home(source)
    target = resolve_inside_home(destination)
    if not origin.is_file():
        raise FileToolError("%s is not a file." % source)
    if target.exists():
        raise FileToolError("%s already exists, so NOVA did not overwrite it." % destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(origin), str(target))
    return "Moved %s to %s" % (origin.name, str(target.parent.relative_to(home_root())))


def _copy_file(source: str, destination: str) -> str:
    origin = resolve_inside_home(source)
    target = resolve_inside_home(destination)
    if not origin.is_file():
        raise FileToolError("%s is not a file." % source)
    if target.exists():
        raise FileToolError("%s already exists, so NOVA did not overwrite it." % destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(str(origin), str(target))
    return "Copied %s to %s" % (origin.name, str(target.parent.relative_to(home_root())))


FILE_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="list_folder",
        description="List the files and folders in one folder inside the user's home.",
        risk=Risk.READ_ONLY,
        validate=_validate_folder,
        handler=_list_folder,
        parameters={"type": "object", "properties": {"path": {"type": "string"}},
                    "required": ["path"]},
    ),
    ToolSpec(
        name="search_files",
        description=("Find files by name pattern under one folder, such as *.pdf in "
                     "Downloads."),
        risk=Risk.READ_ONLY,
        validate=_validate_search,
        handler=_search_files,
        parameters={"type": "object",
                    "properties": {"path": {"type": "string"},
                                   "pattern": {"type": "string"}},
                    "required": ["path", "pattern"]},
    ),
    ToolSpec(
        name="make_folder",
        description="Create one new folder inside the user's home. Never overwrites.",
        risk=Risk.REVERSIBLE,
        validate=_validate_make_folder,
        handler=_make_folder,
        parameters={"type": "object", "properties": {"path": {"type": "string"}},
                    "required": ["path"]},
    ),
    ToolSpec(
        name="move_file",
        description=("Move one file to a new path inside the user's home. Refuses to "
                     "overwrite an existing file."),
        risk=Risk.SENSITIVE,
        validate=_validate_two_paths,
        handler=_move_file,
        parameters={"type": "object",
                    "properties": {"source": {"type": "string"},
                                   "destination": {"type": "string"}},
                    "required": ["source", "destination"]},
    ),
    ToolSpec(
        name="copy_file",
        description=("Copy one file to a new path inside the user's home. Refuses to "
                     "overwrite an existing file."),
        risk=Risk.SENSITIVE,
        validate=_validate_two_paths,
        handler=_copy_file,
        parameters={"type": "object",
                    "properties": {"source": {"type": "string"},
                                   "destination": {"type": "string"}},
                    "required": ["source", "destination"]},
    ),
)


def register_file_tools(registry) -> None:
    for spec in FILE_TOOLS:
        registry.register(spec)
