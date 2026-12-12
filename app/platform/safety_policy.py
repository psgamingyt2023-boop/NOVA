"""The hard safety floor: what NOVA may touch, and what needs the user first.

Deny by default. Three outcomes only:

  allow    inside a declared work root, outside every protected location
  confirm  reversible or sensitive, but the user sees the exact target first
  deny     system paths, boot and driver paths, registry, disks, security
           software, or anything outside the declared work roots

The rules are pure functions over a path or an argv list, so they are testable
without Windows, without a shell and without a live model. A prompt cannot widen
them: every caller asks this module, and the module never reads a prompt.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

ALLOW = "allow"
CONFIRM = "confirm"
DENY = "deny"

READ_ONLY = "read_only"
REVERSIBLE = "reversible"
SENSITIVE = "sensitive"
DESTRUCTIVE = "destructive"

# Directory names that are never writable, whatever root they appear under.
PROTECTED_DIR_NAMES = frozenset({
    "windows", "system32", "syswow64", "winsxs", "winre", "boot", "efi",
    "system volume information", "$recycle.bin", "recovery", "drivers",
    "program files", "program files (x86)", "programdata", "system",
    "library", "usr", "bin", "sbin", "etc",
})
# File types that live in the boot or driver path.
PROTECTED_SUFFIXES = (".sys", ".drv", ".efi", ".mui", ".cat", ".inf")
# Names that must never be written, even inside a work root.
PROTECTED_FILE_NAMES = frozenset({
    "boot.ini", "ntldr", "pagefile.sys", "hiberfil.sys", "sam", "system",
    "security", "software", "default",
})

_DRIVE_ROOT = re.compile(r"^[a-zA-Z]:[\\/]*$")
_PATH_TOKEN = re.compile(r"[a-zA-Z]:[\\/][^\s\"']+|/(?:[^\s\"'/]+/)*[^\s\"'/]{2,}")

# Refused outright. No approval can make these acceptable to an assistant.
DENY_COMMANDS = (
    (r"\bformat(\.com)?\b", "disk formatting"),
    (r"\bdiskpart\b", "disk partitioning"),
    (r"\bclear-disk\b|\binitialize-disk\b|\bremove-partition\b", "disk operations"),
    (r"\bbcdedit\b", "boot configuration"),
    (r"\bbootrec\b", "boot repair"),
    (r"\breg(\.exe)?\s+(add|delete|import|load|restore|copy)\b", "registry writes"),
    (r"\bregedit\b", "the registry editor"),
    (r"\bset-mppreference\b|\badd-mppreference\b|\bremove-mppreference\b",
     "security software settings"),
    (r"\bnetsh\s+(advfirewall|firewall)\b.*\b(set|add|delete|reset)\b",
     "firewall changes"),
    (r"\bdisable-windowsoptionalfeature\b|\bdisable-computerrestore\b",
     "disabling Windows features"),
    (r"\bdisable-(windowsdefender|netadapter|service)\b", "disabling a service"),
    (r"\bvssadmin\b.*\bdelete\b", "deleting shadow copies"),
    (r"\bcipher\b.*\s/w\b", "wiping free space"),
    (r"\btakeown\b|\bicacls\b", "changing ownership or permissions"),
    (r"\bshutdown\b|\brestart-computer\b|\bstop-computer\b", "changing power state"),
    (r"\brm\s+-[a-z]*r[a-z]*f?\s+/(\s|$)", "deleting the filesystem root"),
    (r"\bdel\s+/[fsq]\b.*[a-z]:\\?\s*$", "recursive delete of a drive root"),
    (r":\(\)\s*\{", "a fork bomb"),
)

# Allowed only with the exact target shown to the user first.
CONFIRM_COMMANDS = (
    (r"\b(del|erase)\b", DESTRUCTIVE, "deletes files"),
    (r"\b(rmdir|rd)\b", DESTRUCTIVE, "removes directories"),
    (r"\bremove-item\b", DESTRUCTIVE, "deletes files"),
    (r"\b(move|move-item|rename-item)\b", SENSITIVE, "moves or renames files"),
    (r"\b(copy|copy-item|robocopy)\b", REVERSIBLE, "copies files"),
    (r"\bgit\s+reset\s+--hard\b", DESTRUCTIVE, "discards uncommitted work"),
    (r"\bgit\s+clean\b", DESTRUCTIVE, "deletes untracked files"),
    (r"\bgit\s+push\b", SENSITIVE, "publishes commits"),
    (r"\b(taskkill|stop-process|kill)\b", SENSITIVE, "ends a process"),
    (r"\b(pip|pip3)\s+install\b|\bnpm\s+(install|i|ci)\b|\bpnpm\s+(add|install)\b"
     r"|\byarn\s+(add|install)\b|\bcargo\s+install\b|\bwinget\s+install\b"
     r"|\bchoco\s+install\b", SENSITIVE, "installs software"),
    (r"\b(curl|wget|invoke-webrequest)\b", SENSITIVE, "downloads from the network"),
    (r"\bstart-process\b|\bschtasks\b|\bcrontab\b", SENSITIVE,
     "starts a program or schedules work"),
)

READ_ONLY_COMMANDS = (
    r"^\s*(dir|ls|type|cat|head|tail|more|where|which|find|findstr|rg|grep)\b",
    r"^\s*(git\s+(status|diff|log|show|branch|blame|rev-parse))\b",
    r"^\s*(python|python3|py)\s+-m\s+(pytest|unittest|mypy|ruff|compileall)\b",
    r"^\s*(node|npm\s+test|npm\s+run|pnpm|yarn|npx|tsc|cargo\s+(test|build|check)"
    r"|cmake|make|clang|g\+\+|gcc|pytest|tox)\b",
    r"^\s*(whoami|hostname|systeminfo|ipconfig|tasklist|driverquery)\b",
    r"^\s*(echo|set)\s",
)


@dataclass(frozen=True)
class Verdict:
    action: str
    risk: str
    reason: str
    target: str = ""

    @property
    def allowed(self) -> bool:
        return self.action == ALLOW

    @property
    def needs_confirmation(self) -> bool:
        return self.action == CONFIRM

    @property
    def denied(self) -> bool:
        return self.action == DENY

    def describe(self) -> str:
        where = f" ({self.target})" if self.target else ""
        return f"{self.action}: {self.reason}{where}"


def _system_roots() -> tuple[Path, ...]:
    """The Windows system locations, when this is Windows."""
    candidates: list[Path] = []
    for variable in ("SystemRoot", "windir"):
        value = os.environ.get(variable)
        if value:
            candidates.append(Path(value))
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        value = os.environ.get(variable)
        if value:
            candidates.append(Path(value))
    return tuple(candidates)


def declared_roots(roots: Iterable[str | os.PathLike[str]]) -> tuple[Path, ...]:
    resolved: list[Path] = []
    for root in roots:
        try:
            resolved.append(Path(root).expanduser().resolve())
        except (OSError, RuntimeError):
            continue
    return tuple(resolved)


def _parts(path: Path) -> tuple[str, ...]:
    return tuple(part.casefold() for part in path.parts)


def check_write(path: str | os.PathLike[str],
                roots: Sequence[str | os.PathLike[str]]) -> Verdict:
    """May NOVA write this path at all?"""
    try:
        candidate = Path(path).expanduser()
        resolved = candidate.resolve()
    except (OSError, RuntimeError) as error:
        return Verdict(DENY, DESTRUCTIVE, f"unresolvable path ({error})", str(path))

    text = str(candidate)
    if _DRIVE_ROOT.match(text.strip()):
        return Verdict(DENY, DESTRUCTIVE, "a drive root is never writable", text)

    parts = _parts(resolved)
    for name in parts:
        if name in PROTECTED_DIR_NAMES:
            return Verdict(DENY, DESTRUCTIVE,
                           f"'{name}' is a protected system location", str(resolved))
    for system in _system_roots():
        try:
            resolved.relative_to(system.resolve())
            return Verdict(DENY, DESTRUCTIVE, "inside a Windows system directory",
                           str(resolved))
        except (ValueError, OSError):
            pass
    if resolved.suffix.casefold() in PROTECTED_SUFFIXES:
        return Verdict(DENY, DESTRUCTIVE, "boot and driver files are never writable",
                       str(resolved))
    if resolved.name.casefold() in PROTECTED_FILE_NAMES:
        return Verdict(DENY, DESTRUCTIVE, "this system file is never writable",
                       str(resolved))

    allowed = declared_roots(roots)
    if not allowed:
        return Verdict(DENY, DESTRUCTIVE,
                       "no work root was declared, so nothing is writable", str(resolved))
    for root in allowed:
        try:
            resolved.relative_to(root)
            return Verdict(ALLOW, REVERSIBLE, "inside a declared work root", str(resolved))
        except ValueError:
            continue
    return Verdict(DENY, DESTRUCTIVE,
                   "outside every declared work root", str(resolved))


def check_command(command: str,
                  roots: Sequence[str | os.PathLike[str]] = ()) -> Verdict:
    """May NOVA run this command, and does the user have to see it first?"""
    value = " ".join(str(command or "").split())
    if not value:
        return Verdict(DENY, SENSITIVE, "the command is empty", value)
    low = value.casefold()

    for pattern, why in DENY_COMMANDS:
        if re.search(pattern, low):
            return Verdict(DENY, DESTRUCTIVE, why, value)

    # Any absolute path in the command must sit inside a work root. Single-letter
    # switches such as /s or /f are not paths and must not be read as one.
    for token in _PATH_TOKEN.findall(value):
        verdict = check_write(token, roots)
        if verdict.denied and "declared work root" in verdict.reason:
            return Verdict(DENY, DESTRUCTIVE,
                           "the command names a path outside every work root", token)

    for pattern, risk, why in CONFIRM_COMMANDS:
        if re.search(pattern, low):
            return Verdict(CONFIRM, risk, why, value)

    for pattern in READ_ONLY_COMMANDS:
        if re.search(pattern, low):
            return Verdict(ALLOW, READ_ONLY, "read-only or a project toolchain command", value)

    return Verdict(CONFIRM, SENSITIVE,
                   "not a recognised read-only command, so the user must see it", value)


def work_root_for(path: str | os.PathLike[str],
                  roots: Sequence[str | os.PathLike[str]]) -> Path | None:
    """The declared root that contains this path, if any."""
    try:
        resolved = Path(path).expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    for root in declared_roots(roots):
        try:
            resolved.relative_to(root)
            return root
        except ValueError:
            continue
    return None
