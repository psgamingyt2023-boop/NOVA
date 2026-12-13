"""The second opinion Windows Defender does not give: what is set to run, and what changed.

Defender answers "is this file a known virus". It does not answer "why is this
program starting every time I log in", "what created a scheduled task last night",
or "why is something listening on a port". This module looks at exactly those
places, reports in plain sentences, and touches nothing unless a person confirms
one specific file by its exact path.

Every check can be skipped when it does not apply (not Windows, no permission).
A skipped check is named in the report, never silently dropped.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

log = logging.getLogger("NOVA.pcscan")

SCRIPT_EXTENSIONS = {".ps1", ".vbs", ".js", ".jse", ".bat", ".cmd", ".hta", ".scr"}
BINARY_EXTENSIONS = {".exe", ".dll", ".msi", ".com", ".pif", ".jar"}
SUSPICIOUS_DIRS = ("\\temp\\", "/temp/", "\\downloads\\", "/downloads/",
                   "\\appdata\\local\\temp", "/appdata/local/temp", "\\public\\",
                   "/public/", "\\programdata\\")

RISK_ORDER = {"high": 3, "medium": 2, "low": 1, "info": 0}


@dataclass
class Finding:
    kind: str                       # startup, task, file, extension, listener, hosts
    sentence: str                   # one plain sentence for the person
    location: str                   # the exact path, key, task name or port
    risk: str                       # high | medium | low | info
    evidence: Dict[str, Any] = field(default_factory=dict)
    removable: bool = False         # a file NOVA could quarantine, if confirmed

    @property
    def id(self) -> str:
        return "%s:%s" % (self.kind, self.location)

    def line(self) -> str:
        return "[%s] %s (%s)" % (self.risk.upper(), self.sentence, self.location)


@dataclass
class ScanReport:
    findings: List[Finding] = field(default_factory=list)
    checks_run: List[str] = field(default_factory=list)
    checks_skipped: List[str] = field(default_factory=list)
    started: str = ""
    finished: str = ""
    stopped: bool = False

    def by_risk(self, risk: str) -> List[Finding]:
        return [item for item in self.findings if item.risk == risk]

    def render(self, limit: int = 40) -> str:
        head = ["Persistence and change scan - a second opinion, not a virus scan", ""]
        if not self.findings:
            head.append("Nothing unusual in the places NOVA checked.")
        for finding in sorted(self.findings,
                              key=lambda item: -RISK_ORDER.get(item.risk, 0))[:limit]:
            head.append("  " + finding.line())
        if len(self.findings) > limit:
            head.append("  ... and %d more in the audit log" % (len(self.findings) - limit))
        head.append("")
        head.append("Checked: " + (", ".join(self.checks_run) or "nothing"))
        if self.checks_skipped:
            head.append("Skipped: " + ", ".join(self.checks_skipped))
        head.append("Nothing here was removed. NOVA reports, and removes only what you confirm.")
        return "\n".join(head)


# -- the environment this runs in --------------------------------------------
@dataclass
class Sources:
    """Every operating-system read goes through here, so it can be faked in tests."""
    profile: Path = field(default_factory=lambda: Path(
        os.environ.get("USERPROFILE") or os.environ.get("HOME") or "."))
    program_data: Path = field(default_factory=lambda: Path(
        os.environ.get("PROGRAMDATA", "/nonexistent")))
    is_windows: bool = field(default_factory=lambda: os.name == "nt")
    run_keys: Callable[[], List[Dict[str, str]]] = lambda: []
    scheduled_tasks: Callable[[], str] = lambda: ""
    listeners: Callable[[], str] = lambda: ""
    process_names: Callable[[List[str]], Dict[str, str]] = lambda pids: {}
    signature: Callable[[str], str] = lambda path: ""
    now: Callable[[], datetime] = field(default_factory=lambda: datetime.now)


def _read_run_keys() -> List[Dict[str, str]]:
    if os.name != "nt":
        return []
    import winreg

    out: List[Dict[str, str]] = []
    targets = [
        ("HKCU", winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"),
        ("HKCU", winreg.HKEY_CURRENT_USER,
         r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE,
         r"Software\Microsoft\Windows\CurrentVersion\Run"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE,
         r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE,
         r"Software\Wow6432Node\Microsoft\Windows\CurrentVersion\Run"),
    ]
    for hive, root, path in targets:
        try:
            with winreg.OpenKey(root, path) as key:
                index = 0
                while True:
                    try:
                        name, value, _kind = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    out.append({"hive": hive, "key": path, "name": name,
                                "value": str(value)})
                    index += 1
        except OSError:
            continue
    return out


def _scheduled_tasks() -> str:
    if os.name != "nt":
        return ""
    import subprocess

    done = subprocess.run(["schtasks", "/query", "/fo", "csv", "/v"], capture_output=True,
                          text=True, timeout=120, creationflags=0x08000000)
    return done.stdout or ""


def _listeners() -> str:
    if os.name != "nt":
        return ""
    import subprocess

    done = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=60,
                          creationflags=0x08000000)
    return done.stdout or ""


def _process_names(pids: List[str]) -> Dict[str, str]:
    if os.name != "nt" or not pids:
        return {}
    import subprocess

    out: Dict[str, str] = {}
    try:
        done = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True,
                              text=True, timeout=60, creationflags=0x08000000)
    except Exception:                                     # noqa: BLE001
        return {}
    for row in csv.reader(io.StringIO(done.stdout or "")):
        if len(row) >= 2:
            out[row[1].strip()] = row[0].strip()
    return out


def _signature(path: str) -> str:
    if os.name != "nt":
        return "unknown"
    import subprocess

    script = "(Get-AuthenticodeSignature -FilePath '%s').Status" % str(path).replace("'", "''")
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                               script], capture_output=True, text=True, timeout=45,
                              creationflags=0x08000000)
    except Exception:                                     # noqa: BLE001
        return "unknown"
    return (done.stdout or "").strip() or "unknown"


def default_sources() -> Sources:
    return Sources(run_keys=_read_run_keys, scheduled_tasks=_scheduled_tasks,
                   listeners=_listeners, process_names=_process_names, signature=_signature)


# -- the checks ---------------------------------------------------------------
def check_startup_entries(sources: Sources) -> List[Finding]:
    findings: List[Finding] = []
    for entry in sources.run_keys():
        value = str(entry.get("value") or "")
        lowered = value.casefold()
        risk = "info"
        if any(marker in lowered for marker in ("\\temp\\", "\\downloads\\", "\\public\\")):
            risk = "high"
        elif entry["hive"] == "HKCU" and ("powershell" in lowered or "wscript" in lowered
                                          or "mshta" in lowered or "-enc" in lowered):
            risk = "medium"
        sentence = "%s starts with Windows from %s." % (
            entry.get("name") or "An unnamed entry", entry["hive"] + "\\" + entry["key"])
        if risk != "info":
            sentence += " It points at %s." % value[:160]
        findings.append(Finding("startup", sentence, value or entry.get("name", ""),
                                risk, {"entry": entry}))
    for folder in _startup_folders(sources):
        if not folder.is_dir():
            continue
        for item in sorted(folder.iterdir()):
            if item.name.casefold() == "desktop.ini":
                continue
            findings.append(Finding(
                "startup",
                "Something in the Startup folder runs when you sign in: %s." % item.name,
                str(item), "medium", {"folder": str(folder)}, removable=item.is_file()))
    return findings


def _startup_folders(sources: Sources) -> List[Path]:
    user = (sources.profile / "AppData" / "Roaming" / "Microsoft" / "Windows"
            / "Start Menu" / "Programs" / "Startup")
    common = (sources.program_data / "Microsoft" / "Windows" / "Start Menu"
              / "Programs" / "Startup")
    return [user, common]


def check_recent_files(sources: Sources, days: int = 7,
                       limit: int = 400) -> List[Finding]:
    findings: List[Finding] = []
    cutoff = (sources.now() - timedelta(days=days)).replace(tzinfo=None)
    for folder in _user_folders(sources):
        if not folder.is_dir():
            continue
        for path in _walk(folder, limit=limit):
            if path.suffix.casefold() not in (BINARY_EXTENSIONS | SCRIPT_EXTENSIONS):
                continue
            try:
                modified = datetime.fromtimestamp(path.stat().st_mtime)
            except OSError:
                continue
            if modified < cutoff:
                continue
            suffix = path.suffix.casefold()
            risk = "medium" if suffix in SCRIPT_EXTENSIONS else "low"
            if "temp" in str(path).casefold() and suffix in BINARY_EXTENSIONS:
                risk = "high"
            signature = ""
            if suffix in BINARY_EXTENSIONS and sources.is_windows:
                signature = str(sources.signature(str(path)) or "")
                if signature and signature.casefold() not in ("valid", "unknown", ""):
                    risk = "high"
            sentence = "%s was changed %s." % (
                path.name, modified.strftime("%d %b %Y, %H:%M"))
            if signature and signature.casefold() not in ("valid", "unknown", ""):
                sentence += " Its signature is %s." % signature
            findings.append(Finding("file", sentence, str(path), risk,
                                    {"modified": modified.isoformat(),
                                     "signature": signature}, removable=True))
    return findings


def _user_folders(sources: Sources) -> List[Path]:
    profile = sources.profile
    return [profile / "Desktop", profile / "Downloads", profile / "Documents",
            profile / "AppData" / "Local" / "Temp"]


def _walk(folder: Path, limit: int) -> Iterable[Path]:
    count = 0
    for root, _dirs, files in os.walk(folder):
        for name in files:
            count += 1
            if count > limit:
                return
            yield Path(root) / name


def check_scheduled_tasks(sources: Sources, days: int = 14) -> List[Finding]:
    text = sources.scheduled_tasks()
    if not text.strip():
        return []
    findings: List[Finding] = []
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return findings
    header = [cell.strip().casefold() for cell in rows[0]]

    def column(*names: str) -> int:
        for name in names:
            if name in header:
                return header.index(name)
        return -1

    name_at = column("taskname")
    run_at = column("task to run")
    status_at = column("status", "scheduled task state")
    created_at = column("created on", "date created")
    if name_at < 0 or run_at < 0:
        return findings
    cutoff = (sources.now() - timedelta(days=days)).replace(tzinfo=None)
    for row in rows[1:]:
        if len(row) <= max(name_at, run_at):
            continue
        name = row[name_at].strip()
        action = row[run_at].strip()
        if not name or name.casefold() == "taskname":
            continue
        lowered = action.casefold()
        created = row[created_at].strip() if 0 <= created_at < len(row) else ""
        status = row[status_at].strip() if 0 <= status_at < len(row) else ""
        risk = "info"
        reasons: List[str] = []
        if any(marker in lowered for marker in SUSPICIOUS_DIRS):
            risk = "high"
            reasons.append("it runs from a temporary or downloads folder")
        if created:
            for pattern in ("%d-%m-%Y", "%m/%d/%Y", "%d/%m/%Y", "%Y-%m-%d"):
                try:
                    when = datetime.strptime(created.split(" ")[0], pattern)
                except ValueError:
                    continue
                if when >= cutoff:
                    risk = "high" if risk == "high" else "medium"
                    reasons.append("it was created on " + created.split(" ")[0])
                break
        if not action or action.casefold() in ("n/a", "none"):
            risk = "high"
            reasons.append("it has no action NOVA can read")
        if status.casefold().startswith("disabled"):
            risk = "info" if risk == "info" else "low"
        if risk == "info":
            continue
        sentence = "Scheduled task '%s' %s." % (
            name, " and ".join(reasons) or "looks unusual")
        if action:
            sentence += " It runs: %s" % action[:160]
        findings.append(Finding("task", sentence, name, risk,
                                {"action": action, "created": created, "status": status}))
    return findings


def check_listeners(sources: Sources) -> List[Finding]:
    text = sources.listeners()
    if not text.strip():
        return []
    pids: List[str] = []
    rows: List[tuple] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4 or "LISTEN" not in line.upper():
            continue
        local, pid = parts[1], parts[-1]
        if not pid.isdigit():
            continue
        port = local.rsplit(":", 1)[-1]
        pids.append(pid)
        rows.append((local, port, pid))
    names = sources.process_names(sorted(set(pids)))
    findings: List[Finding] = []
    for local, port, pid in rows:
        if port in ("135", "139", "445", "5040", "7680", "49664", "49665", "49666",
                    "49667"):
            continue
        try:
            if int(port) > 49151:
                continue
        except ValueError:
            continue
        process = names.get(pid, "")
        if not process:
            findings.append(Finding(
                "listener",
                "Something is listening on port %s and NOVA could not name the program."
                % port, "%s:%s" % (local, port), "medium", {"pid": pid}))
        elif any(marker in process.casefold() for marker in ("temp", "downloads")):
            findings.append(Finding(
                "listener",
                "%s is listening on port %s from a temporary folder." % (process, port),
                "%s:%s" % (local, port), "high", {"pid": pid, "process": process}))
    return findings


def check_hosts_file(sources: Sources) -> List[Finding]:
    hosts = sources.program_data.parent / "System32" / "drivers" / "etc" / "hosts"
    if not hosts.is_file():
        return []
    entries: List[str] = []
    try:
        for line in hosts.read_text(encoding="utf-8", errors="replace").splitlines():
            clean = line.split("#", 1)[0].strip()
            if not clean:
                continue
            if len(clean.split()) >= 2:
                entries.append(clean)
    except OSError:
        return []
    redirected = [item for item in entries
                  if item.split()[0] not in ("127.0.0.1", "::1", "0.0.0.0")]
    if not entries:
        return []
    if len(entries) > 20 or redirected:
        return [Finding(
            "hosts",
            "The hosts file has %d entries, %d of them pointing real names at another "
            "address." % (len(entries), len(redirected)),
            str(hosts), "medium" if redirected else "low", {"entries": entries[:20]})]
    return []


def check_browser_extensions(sources: Sources) -> List[Finding]:
    findings: List[Finding] = []
    roots = [sources.profile / "AppData" / "Local" / browser / "User Data"
             for browser in ("Google/Chrome", "Microsoft/Edge",
                             "BraveSoftware/Brave-Browser")]
    cutoff = (sources.now() - timedelta(days=30)).replace(tzinfo=None)
    for root in roots:
        if not root.is_dir():
            continue
        for profile in root.glob("*"):
            extensions = profile / "Extensions"
            if not extensions.is_dir():
                continue
            for extension in extensions.iterdir():
                versions = [item for item in extension.iterdir() if item.is_dir()]
                if not versions:
                    continue
                manifest = versions[0] / "manifest.json"
                name = extension.name
                if manifest.is_file():
                    try:
                        data = json.loads(manifest.read_text(encoding="utf-8",
                                                            errors="replace"))
                        name = str(data.get("name") or name)
                    except (OSError, json.JSONDecodeError):
                        pass
                try:
                    added = datetime.fromtimestamp(extension.stat().st_mtime)
                except OSError:
                    continue
                if added < cutoff:
                    continue
                findings.append(Finding(
                    "extension",
                    "Browser extension '%s' was added to %s on %s." % (
                        name[:60], profile.name, added.strftime("%d %b %Y")),
                    str(extension), "low", {"profile": str(profile), "name": name}))
    return findings


# -- one scan, interruptible, with progress -----------------------------------
CHECKS = (
    ("startup", "start-up entries", check_startup_entries),
    ("tasks", "scheduled tasks", check_scheduled_tasks),
    ("files", "recent executables and scripts", check_recent_files),
    ("listeners", "network listeners", check_listeners),
    ("extensions", "browser extensions", check_browser_extensions),
    ("hosts", "hosts file", check_hosts_file),
)

WINDOWS_ONLY = {"startup", "tasks", "listeners", "hosts"}


class PcScan:
    """Run the checks one at a time so the live view can show each one and stop."""

    def __init__(self, sources: Optional[Sources] = None,
                 on_event: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        self.sources = sources or default_sources()
        self.on_event = on_event
        self.stop_requested = False

    def stop(self) -> None:
        self.stop_requested = True

    def _event(self, **payload: Any) -> None:
        if self.on_event is not None:
            try:
                self.on_event(payload)
            except Exception:                              # noqa: BLE001
                log.exception("scan event handler failed")

    def run(self, audit_path: Optional[Path] = None) -> ScanReport:
        report = ScanReport(started=datetime.now().isoformat(timespec="seconds"))
        total = len(CHECKS)
        for index, (key, label, check) in enumerate(CHECKS, start=1):
            if self.stop_requested:
                report.stopped = True
                break
            self._event(stage="check", detail=label, step=index, total=total)
            try:
                found = check(self.sources)
            except Exception as error:                     # noqa: BLE001
                log.exception("check failed: %s", key)
                report.checks_skipped.append("%s (%s)" % (label, str(error)[:80]))
                continue
            if key in WINDOWS_ONLY and not self.sources.is_windows:
                report.checks_skipped.append("%s (this PC is not Windows)" % label)
            else:
                report.checks_run.append(label)
            report.findings.extend(found)
        report.finished = datetime.now().isoformat(timespec="seconds")
        if audit_path is not None:
            self._write_audit(report, audit_path)
        self._event(stage="done", detail=report.render()[:2000], stopped=report.stopped)
        return report

    @staticmethod
    def _write_audit(report: ScanReport, path: Path) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                for finding in report.findings:
                    handle.write(json.dumps({
                        "when": report.finished, "kind": finding.kind,
                        "risk": finding.risk, "location": finding.location,
                        "sentence": finding.sentence,
                    }, ensure_ascii=False) + "\n")
        except OSError:
            log.exception("could not write the scan audit log")


# -- quarantine, only on explicit confirmation --------------------------------
@dataclass
class QuarantineEntry:
    entry_id: str
    original: str
    stored: str
    when: str


class Quarantine:
    """Move one confirmed file aside. Reversible, and it never deletes."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.manifest = self.root / "manifest.json"

    def _load(self) -> List[Dict[str, str]]:
        if not self.manifest.is_file():
            return []
        try:
            return json.loads(self.manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self, entries: List[Dict[str, str]]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest.write_text(json.dumps(entries, indent=2), encoding="utf-8")

    def add(self, path: str) -> QuarantineEntry:
        source = Path(path)
        if not source.is_file():
            raise FileNotFoundError(str(path))
        self.root.mkdir(parents=True, exist_ok=True)
        entry_id = "q%d" % int(time.time() * 1000)
        stored = self.root / ("%s-%s" % (entry_id, source.name))
        shutil.move(str(source), str(stored))
        entry = QuarantineEntry(entry_id, str(source), str(stored),
                                datetime.now().isoformat(timespec="seconds"))
        entries = self._load()
        entries.append({"entry_id": entry.entry_id, "original": entry.original,
                        "stored": entry.stored, "when": entry.when})
        self._save(entries)
        return entry

    def entries(self) -> List[QuarantineEntry]:
        return [QuarantineEntry(**item) for item in self._load()]

    def restore(self, entry_id: str) -> QuarantineEntry:
        entries = self._load()
        for item in entries:
            if item["entry_id"] == entry_id:
                stored = Path(item["stored"])
                original = Path(item["original"])
                if not stored.is_file():
                    raise FileNotFoundError(item["stored"])
                original.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(stored), str(original))
                entries.remove(item)
                self._save(entries)
                return QuarantineEntry(**item)
        raise KeyError(entry_id)
