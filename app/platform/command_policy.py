"""Fail-closed policy for future Windows command-line capabilities.

This module does not execute commands. It only identifies a tiny set of
read-only diagnostic commands that a future structured executor may expose.
Raw commands outside this allowlist are never automatically run.
"""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class CommandDecision:
    allowed: bool
    category: str
    reason: str


# Exact, read-only diagnostics. Keep this list deliberately small.
_READ_ONLY = (
    re.compile(r"whoami", re.IGNORECASE),
    re.compile(r"hostname", re.IGNORECASE),
    re.compile(r"ver", re.IGNORECASE),
    re.compile(r"systeminfo", re.IGNORECASE),
    re.compile(r"ipconfig(?:\s+/all)?", re.IGNORECASE),
    re.compile(r"tasklist", re.IGNORECASE),
    re.compile(r"driverquery", re.IGNORECASE),
    re.compile(r"powershell(?:\.exe)?\s+-NoProfile\s+-Command\s+['\"]Get-(?:ComputerInfo|Process|Service|Volume)['\"]", re.IGNORECASE),
)

_DANGEROUS = re.compile(
    r"\b(format|diskpart|bcdedit|bootrec|reg\s+(?:delete|add)|"
    r"shutdown|restart-computer|stop-computer|"
    r"remove-item|del|erase|rmdir|rd|"
    r"disable-(?:computerrestore|windowsoptionalfeature|netadapter|service)|"
    r"set-executionpolicy|"
    r"clear-disk|initialize-disk|remove-partition|"
    r"cipher\s+/w|"
    r"takeown|icacls)\b",
    re.IGNORECASE,
)


def evaluate_command(command: str) -> CommandDecision:
    """Return a conservative decision; never execute or rewrite the input."""
    value = str(command or "").strip()
    if not value:
        return CommandDecision(False, "invalid", "The command is empty.")
    if len(value) > 500 or any(ord(ch) < 32 for ch in value):
        return CommandDecision(False, "invalid", "The command is too long or contains control characters.")
    if any(token in value for token in ("&", "|", ";", ">", "<", "`", "$(", "\\n", "\\r")):
        return CommandDecision(False, "blocked", "Command chaining, redirection and script expressions are not permitted.")
    if _DANGEROUS.search(value):
        return CommandDecision(False, "blocked", "This command can alter, damage or disable Windows or user data. NOVA blocks raw execution.")
    if any(pattern.fullmatch(value) for pattern in _READ_ONLY):
        return CommandDecision(True, "read_only", "Recognized read-only diagnostic command. Execution still requires a registered NOVA action.")
    return CommandDecision(False, "not_allowlisted", "This command is not in NOVA's small read-only allowlist; it will not be run as raw shell text.")
