"""Fail-closed policy and fixed-argv runner for read-only Windows diagnostics.

Raw command text is never passed to a shell. Only exact diagnostic phrases map
to fixed executable argument arrays; all other commands are rejected.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import sys


@dataclass(frozen=True)
class CommandDecision:
    allowed: bool
    category: str
    reason: str


_COMMAND_ARGV = {
    "whoami": ["whoami.exe"],
    "hostname": ["hostname.exe"],
    "systeminfo": ["systeminfo.exe"],
    "ipconfig": ["ipconfig.exe"],
    "ipconfig /all": ["ipconfig.exe", "/all"],
    "tasklist": ["tasklist.exe"],
    "driverquery": ["driverquery.exe"],
}
READ_ONLY_COMMANDS = tuple(_COMMAND_ARGV)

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
    """Classify a request without executing it."""
    value = str(command or "").strip()
    if not value:
        return CommandDecision(False, "invalid", "The command is empty.")
    if len(value) > 500 or any(ord(ch) < 32 for ch in value):
        return CommandDecision(False, "invalid", "The command is too long or contains control characters.")
    if any(token in value for token in ("&", "|", ";", ">", "<", "`", "$(", "\\n", "\\r")):
        return CommandDecision(False, "blocked", "Command chaining, redirection and script expressions are not permitted.")
    if _DANGEROUS.search(value):
        return CommandDecision(False, "blocked", "This command can alter, damage or disable Windows or user data. NOVA blocks raw execution.")
    if value.casefold() in _COMMAND_ARGV:
        return CommandDecision(True, "read_only", "Recognized read-only diagnostic. It can run only through NOVA's fixed-argument action.")
    return CommandDecision(False, "not_allowlisted", "This command is not in NOVA's read-only allowlist; raw shell execution is disabled.")


def command_argv(command: str) -> list[str] | None:
    """Translate an exact approved diagnostic into fixed argv."""
    if not evaluate_command(command).allowed:
        return None
    system_root = os.environ.get("SystemRoot")
    if not system_root:
        return None
    executable, *arguments = _COMMAND_ARGV[str(command).strip().casefold()]
    system_executable = Path(system_root) / "System32" / executable
    if not system_executable.is_file():
        return None
    return [str(system_executable), *arguments]


def run_read_only_diagnostic(command: str, runner=subprocess.run) -> str:
    """Run one fixed diagnostic with shell=False, a timeout and bounded output."""
    argv = command_argv(command)
    if not argv:
        raise ValueError(evaluate_command(command).reason)
    if sys.platform != "win32":
        raise OSError("Read-only Windows diagnostics are available only on Windows.")
    try:
        result = runner(
            argv, shell=False, capture_output=True, text=True, timeout=20,
            check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as error:
        raise TimeoutError("The diagnostic exceeded NOVA's 20-second limit.") from error
    output = (result.stdout or "").strip()
    if result.returncode and result.stderr:
        output = (output + "\\n" + result.stderr.strip()).strip()
    if not output:
        output = f"Diagnostic finished with exit code {result.returncode}; no output was returned."
    return output[:12000]
