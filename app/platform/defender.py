"""Drive Windows Defender through its own documented interfaces, and say what it said.

What this is: a front end for the antivirus Windows already ships. It starts a
quick or full scan, reads the threat list and the scan history, and turns them
into plain sentences. It is not a virus engine and it does not pretend to be one.

What it refuses to do: delete anything on its own. Removal is offered for a
specific threat, and only runs when a person confirms that exact threat.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

log = logging.getLogger("NOVA.defender")

PS = ("powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
      "-Command")

SEVERITY = {0: "unknown", 1: "low", 2: "moderate", 3: "moderate", 4: "high",
            5: "severe"}

PLAIN = {
    "severe": "Windows Defender rates this severe",
    "high": "Windows Defender rates this high risk",
    "moderate": "Windows Defender rates this moderate risk",
    "low": "Windows Defender rates this low risk",
    "unknown": "Windows Defender did not give a rating",
}


@dataclass
class DefenderState:
    available: bool = False
    note: str = ""                     # one plain sentence, always filled
    antivirus_enabled: bool = False
    realtime_enabled: bool = False
    engine: str = ""
    signature_version: str = ""
    signature_age_days: Optional[int] = None
    third_party: List[str] = field(default_factory=list)
    needs_elevation: bool = False
    scan_in_progress: bool = False
    exclusions: List[str] = field(default_factory=list)

    def render(self) -> str:
        lines = [self.note]
        if self.signature_version:
            age = (" (%d days old)" % self.signature_age_days
                   if self.signature_age_days is not None else "")
            lines.append("Definitions: " + self.signature_version + age)
        if self.engine:
            lines.append("Engine: " + self.engine)
        if self.exclusions:
            lines.append("Excluded from scans: " + ", ".join(self.exclusions[:8]))
        return "\n".join(lines)


@dataclass
class ThreatRow:
    threat_id: str
    name: str
    severity: str
    active: bool
    resources: List[str] = field(default_factory=list)
    detected_at: str = ""

    def sentence(self) -> str:
        where = ", ".join(self.resources[:3]) or "no file path reported"
        state = "still active" if self.active else "no longer active"
        return "%s: %s found at %s, %s." % (
            PLAIN.get(self.severity, PLAIN["unknown"]), self.name, where, state)


def is_windows() -> bool:
    return os.name == "nt"


def is_admin() -> bool:
    if not is_windows():
        return False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:                                      # noqa: BLE001
        return False


def powershell(script: str, timeout: float = 45.0) -> str:
    """Run one PowerShell script and return its stdout. Raises on failure."""
    done = subprocess.run([*PS, script], capture_output=True, text=True,
                          timeout=timeout, creationflags=_no_window())
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout or "PowerShell failed").strip()[:400])
    return done.stdout or ""


def _no_window() -> int:
    return 0x08000000 if is_windows() else 0


def _json(script: str, timeout: float = 45.0, ps=None) -> Any:
    raw = (ps or powershell)(script, timeout) if ps else powershell(script, timeout)
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        log.warning("Defender returned something that is not JSON: %s", text[:200])
        return None


def defender_state(ps=None) -> DefenderState:
    """Is Defender there, is it on, and is anything else doing the job instead."""
    if not is_windows() and ps is None:
        return DefenderState(
            available=False,
            note="This is not Windows, so Windows Defender cannot be driven from here.")
    state = DefenderState(available=True)
    status = _json("Get-MpComputerStatus | Select-Object "
                   "AntivirusEnabled,RealTimeProtectionEnabled,AMEngineVersion,"
                   "AntivirusSignatureVersion,AntivirusSignatureAge,ScanInProgress,"
                   "AntivirusSignatureLastUpdated | ConvertTo-Json -Compress", ps=ps)
    if not isinstance(status, dict):
        state.available = False
        state.note = ("Windows Defender did not answer. It may be turned off by policy, "
                      "or replaced by another antivirus.")
    else:
        state.antivirus_enabled = bool(status.get("AntivirusEnabled"))
        state.realtime_enabled = bool(status.get("RealTimeProtectionEnabled"))
        state.engine = str(status.get("AMEngineVersion") or "")
        state.signature_version = str(status.get("AntivirusSignatureVersion") or "")
        age = status.get("AntivirusSignatureAge")
        state.signature_age_days = int(age) if isinstance(age, (int, float)) else None
        state.scan_in_progress = bool(status.get("ScanInProgress"))
    products = _json("Get-CimInstance -Namespace root/SecurityCenter2 "
                     "-ClassName AntiVirusProduct | Select-Object displayName,productState "
                     "| ConvertTo-Json -Compress", ps=ps)
    if isinstance(products, dict):
        products = [products]
    for product in products or []:
        name = str(product.get("displayName") or "")
        if name and "defender" not in name.casefold():
            state.third_party.append(name)
    exclusions = _json("(Get-MpPreference).ExclusionPath | ConvertTo-Json -Compress", ps=ps)
    if isinstance(exclusions, str):
        state.exclusions = [exclusions]
    elif isinstance(exclusions, list):
        state.exclusions = [str(item) for item in exclusions]
    state.needs_elevation = not is_admin()
    state.note = _state_sentence(state)
    return state


def _state_sentence(state: DefenderState) -> str:
    if not state.available:
        return state.note
    if state.third_party and not state.antivirus_enabled:
        return ("%s is handling virus protection on this PC, so Windows Defender is "
                "standing down. NOVA can still list what %s has found, but scans are "
                "its job, not Defender's." % (", ".join(state.third_party), state.third_party[0]))
    if not state.antivirus_enabled:
        return ("Windows Defender is turned off on this PC. NOVA cannot scan until it is "
                "back on: Windows Security, Virus and threat protection, then turn "
                "real-time protection on.")
    if not state.realtime_enabled:
        return ("Windows Defender is installed but real-time protection is off, so new "
                "files are not being watched. Turn it on in Windows Security, Virus and "
                "threat protection.")
    return "Windows Defender is on and watching, and NOVA can drive it."


def list_threats(ps=None) -> List[ThreatRow]:
    rows = _json("Get-MpThreat | Select-Object ThreatID,ThreatName,SeverityID,IsActive,"
                 "Resources | ConvertTo-Json -Compress -Depth 4", ps=ps)
    if isinstance(rows, dict):
        rows = [rows]
    out: List[ThreatRow] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        severity_id = row.get("SeverityID")
        try:
            severity = SEVERITY.get(int(severity_id), "unknown")
        except (TypeError, ValueError):
            severity = "unknown"
        resources = row.get("Resources") or []
        if isinstance(resources, str):
            resources = [resources]
        out.append(ThreatRow(
            threat_id=str(row.get("ThreatID") or ""),
            name=str(row.get("ThreatName") or "unnamed threat"),
            severity=severity,
            active=bool(row.get("IsActive")),
            resources=[str(item) for item in resources][:10],
        ))
    return out


def scan_history(ps=None, limit: int = 25) -> List[Dict[str, str]]:
    rows = _json("Get-MpThreatDetection | Sort-Object InitialDetectionTime -Descending "
                 "| Select-Object -First %d ThreatID,ThreatName,InitialDetectionTime,"
                 "ActionSuccess,Resources | ConvertTo-Json -Compress -Depth 4" % int(limit),
                 ps=ps)
    if isinstance(rows, dict):
        rows = [rows]
    out: List[Dict[str, str]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        resources = row.get("Resources") or []
        if isinstance(resources, str):
            resources = [resources]
        out.append({
            "name": str(row.get("ThreatName") or ""),
            "when": str(row.get("InitialDetectionTime") or ""),
            "handled": "yes" if row.get("ActionSuccess") else "no",
            "where": ", ".join(str(item) for item in resources[:3]),
        })
    return out


class DefenderScan:
    """A scan you can watch and interrupt, not a black box that blocks the app."""

    def __init__(self, on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
                 run: Optional[Callable[..., Any]] = None) -> None:
        self.on_event = on_event
        self._run = run or subprocess.run
        self._process: Optional[subprocess.Popen] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.progress: Optional[int] = None      # None when Defender does not say
        self.stage = "idle"
        self.lines: List[str] = []
        self.error = ""

    def _event(self, **payload: Any) -> None:
        if self.on_event is not None:
            try:
                self.on_event(payload)
            except Exception:                              # noqa: BLE001
                log.exception("scan event handler failed")

    def start(self, kind: str = "quick") -> bool:
        if self._thread and self._thread.is_alive():
            return False
        if not is_windows():
            self.error = "Scanning needs Windows Defender, and this is not Windows."
            self._event(stage="error", detail=self.error)
            return False
        self._stop.clear()
        self.progress = None
        self.stage = "starting"
        self._thread = threading.Thread(target=self._work, args=(kind,), daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        """Stop now: Defender's own scan process is ended, not waited for."""
        self._stop.set()
        process = self._process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except Exception:                              # noqa: BLE001
                log.exception("could not stop the scan process")

    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _work(self, kind: str) -> None:
        binary = _mpcmdrun()
        if not binary:
            self.error = ("Windows Defender's scanner (MpCmdRun.exe) was not found, so the "
                          "scan could not start.")
            self.stage = "error"
            self._event(stage="error", detail=self.error)
            return
        scan_type = "2" if str(kind).lower().startswith("full") else "1"
        command = [binary, "-Scan", "-ScanType", scan_type]
        self.stage = "scanning"
        self._event(stage="scanning", detail="Windows Defender is scanning",
                    progress=None)
        try:
            self._process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                creationflags=_no_window())
        except Exception as error:                         # noqa: BLE001
            self.error = "The scan could not start: " + str(error)
            self.stage = "error"
            self._event(stage="error", detail=self.error)
            return
        assert self._process.stdout is not None
        for line in self._process.stdout:
            if self._stop.is_set():
                break
            text = line.strip()
            if not text:
                continue
            self.lines.append(text)
            match = re.search(r"(\d{1,3})\s*%", text)
            if match:
                self.progress = min(100, int(match.group(1)))
            self._event(stage="progress", detail=text[:300], progress=self.progress)
        self._process.wait()
        stopped = self._stop.is_set()
        if stopped:
            self.stage = "stopped"
            self._event(stage="stopped", detail="Scan stopped on request")
            return
        code = self._process.returncode
        self.stage = "done" if code == 0 else "error"
        if code != 0:
            self.error = ("Windows Defender's scanner exited with code %s. That usually "
                          "means it needs elevation or another antivirus has taken over."
                          % code)
        self.progress = 100 if code == 0 else self.progress
        self._event(stage=self.stage, detail=self.error or "Scan finished",
                    progress=self.progress)


def _mpcmdrun() -> str:
    found = shutil.which("MpCmdRun.exe")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        candidate = os.path.join(base, "Windows Defender", "MpCmdRun.exe")
        if os.path.isfile(candidate):
            return candidate
    return ""


def remove_threat(threat_id: str, ps=None) -> Dict[str, Any]:
    """Remove one named threat. Only ever called after a person confirms that one."""
    if not is_windows():
        return {"ok": False, "detail": "Removal needs Windows Defender, and this is not Windows."}
    if not str(threat_id).strip():
        return {"ok": False, "detail": "No threat was named, so nothing was removed."}
    try:
        (ps or powershell)("Remove-MpThreat -ThreatID %s" % int(str(threat_id)), 120)
    except Exception as error:                             # noqa: BLE001
        return {"ok": False, "detail": "Defender refused the removal: " + str(error)[:300]}
    return {"ok": True, "detail": "Defender removed threat " + str(threat_id) + "."}
