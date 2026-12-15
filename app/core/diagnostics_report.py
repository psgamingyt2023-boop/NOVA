"""One file he can send, so the next round is a fix and not a guess.

Everything a person needs to reproduce a problem and everything a developer needs
to understand it, in one Markdown file: the version, the OS build, the check
results, what was repaired, and the last errors with credentials scrubbed.

It contains no keys and no personal memory content. That is deliberate: the file
is meant to be sent.
"""
from __future__ import annotations

import logging
import os
import re
import platform
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from app.core import secret_guard
from app.core.audit_log import redact
from app.core.personal_memory import scrub_secrets

log = logging.getLogger("NOVA.diagnostics")


EXTRA_SECRET_PATTERNS = (
    re.compile(r"\bgsk_[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{10,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{8,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{8,}"),
    re.compile(r"\bxox[abpsr]-[A-Za-z0-9\-]{8,}"),
)


def _scrub(text: str) -> str:
    """Scrub key shapes first, then anything the memory scrubber recognises."""
    value = secret_guard.scrub(str(text))
    value = redact(value)
    for pattern in EXTRA_SECRET_PATTERNS:
        value = pattern.sub("[redacted]", value)
    return scrub_secrets(value)


@dataclass
class DiagnosticsInput:
    version: str = ""
    checks: List[Any] = field(default_factory=list)          # health.Check objects
    repairs: List[Any] = field(default_factory=list)         # self_heal.Repair objects
    errors: List[str] = field(default_factory=list)
    reproduction: str = ""
    extra: Dict[str, str] = field(default_factory=dict)


def os_summary() -> Dict[str, str]:
    summary = {
        "os": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python": platform.python_version(),
    }
    if os.name == "nt":
        try:
            summary["windows_build"] = str(sys.getwindowsversion())
        except AttributeError:
            pass
    return summary


def build_report(data: DiagnosticsInput) -> str:
    lines = ["# NOVA diagnostic report", ""]
    lines.append("Written " + datetime.now().strftime("%d %b %Y, %H:%M"))
    lines.append("")
    lines.append("## What this is")
    lines.append("")
    lines.append("A record of what NOVA checked on this PC, what it repaired, and what "
                 "went wrong. It contains no keys, no passwords and no saved memory. "
                 "Send it as it is.")
    lines.append("")
    lines.append("## Version")
    lines.append("")
    lines.append("- NOVA: " + (data.version or "unknown"))
    for key, value in os_summary().items():
        lines.append("- %s: %s" % (key, value))
    for key, value in data.extra.items():
        lines.append("- %s: %s" % (key, _scrub(str(value))))
    lines.append("")
    lines.append("## Checks")
    lines.append("")
    if data.checks:
        for check in data.checks:
            state = "OK" if getattr(check, "ok", False) else "FAILED"
            detail = str(getattr(check, "detail", "") or "")
            action = str(getattr(check, "action", "") or "")
            name = str(getattr(check, "name", "check"))
            lines.append("- **%s** - %s: %s%s" % (
                name, state, detail, (" " + action) if action and not getattr(check, "ok", False) else ""))
    else:
        lines.append("- no checks were recorded")
    lines.append("")
    lines.append("## Repairs attempted")
    lines.append("")
    if data.repairs:
        for repair in data.repairs:
            lines.append("- %s - %s" % (
                "FIXED" if getattr(repair, "fixed", False) else "NOT FIXED",
                str(getattr(repair, "line", "") or getattr(repair, "check", ""))))
            changed = getattr(repair, "changed", []) or []
            if changed:
                lines.append("  - touched: " + ", ".join(str(item) for item in changed[:6]))
    else:
        lines.append("- nothing needed repair")
    lines.append("")
    lines.append("## Last errors")
    lines.append("")
    if data.errors:
        for error in data.errors[-20:]:
            lines.append("- " + _scrub(str(error))[:600])
    else:
        lines.append("- none recorded")
    lines.append("")
    lines.append("## How to reproduce")
    lines.append("")
    lines.append(data.reproduction.strip() or
                 "- Start NOVA, open Settings > Advanced, press Run first-run check, and "
                 "send this file with a note about what happened just before.")
    lines.append("")
    return "\n".join(lines)


def write_report(path: str | Path, data: DiagnosticsInput) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(build_report(data), encoding="utf-8")
    return target


def default_report_path(data_dir: str | Path, version: str = "") -> Path:
    folder = Path(data_dir) / "reports"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    suffix = ("-" + version) if version else ""
    return folder / ("NOVA-diagnostic%s-%s.md" % (suffix, stamp))
