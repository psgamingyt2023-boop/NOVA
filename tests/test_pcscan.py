"""The second-opinion scan reports, and touches nothing without a confirmation."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.platform import defender
from app.platform.persistence_scan import (
    Finding, PcScan, Quarantine, ScanReport, Sources, check_browser_extensions,
    check_hosts_file, check_listeners, check_recent_files, check_scheduled_tasks,
    check_startup_entries,
)


# -- Defender ----------------------------------------------------------------
def test_defender_on_another_os_says_so_plainly(monkeypatch):
    """The sentence is for a machine that is not Windows, so say that is the machine."""
    monkeypatch.setattr(defender, "is_windows", lambda: False)
    state = defender.defender_state()
    assert state.available is False
    assert "not Windows" in state.note


def test_defender_that_is_on_and_watching():
    def ps(script, timeout=45):
        if "Get-MpComputerStatus" in script:
            return json.dumps({"AntivirusEnabled": True, "RealTimeProtectionEnabled": True,
                               "AMEngineVersion": "1.1.24080.9",
                               "AntivirusSignatureVersion": "1.425.6.0",
                               "AntivirusSignatureAge": 1, "ScanInProgress": False})
        if "AntiVirusProduct" in script:
            return json.dumps([{"displayName": "Windows Defender", "productState": 397568}])
        return "[]"

    state = defender.defender_state(ps=ps)
    assert state.antivirus_enabled and state.realtime_enabled
    assert state.signature_age_days == 1
    assert state.third_party == []
    assert "on and watching" in state.note
    assert "1 days old" in state.render()


def test_another_antivirus_took_over():
    def ps(script, timeout=45):
        if "Get-MpComputerStatus" in script:
            return json.dumps({"AntivirusEnabled": False, "RealTimeProtectionEnabled": False})
        if "AntiVirusProduct" in script:
            return json.dumps({"displayName": "Acme Shield", "productState": 1})
        return "[]"

    state = defender.defender_state(ps=ps)
    assert state.third_party == ["Acme Shield"]
    assert "Acme Shield is handling virus protection" in state.note


def test_defender_installed_but_realtime_off():
    def ps(script, timeout=45):
        if "Get-MpComputerStatus" in script:
            return json.dumps({"AntivirusEnabled": True, "RealTimeProtectionEnabled": False})
        if "AntiVirusProduct" in script:
            return json.dumps({"displayName": "Windows Defender"})
        return "[]"

    assert "real-time protection is off" in defender.defender_state(ps=ps).note


def test_threats_become_plain_sentences():
    def ps(script, timeout=45):
        return json.dumps([{"ThreatID": 2147, "ThreatName": "Trojan:Win32/Emotet",
                            "SeverityID": 5, "IsActive": True,
                            "Resources": ["C:\\Users\\Poorav\\Downloads\\invoice.exe"]}])

    rows = defender.list_threats(ps=ps)
    assert rows[0].severity == "severe"
    sentence = rows[0].sentence()
    assert "Trojan:Win32/Emotet" in sentence
    assert "invoice.exe" in sentence
    assert "still active" in sentence


def test_scan_history_is_readable():
    def ps(script, timeout=45):
        return json.dumps({"ThreatName": "PUA:Win32/Foo", "InitialDetectionTime": "2026-12-01",
                           "ActionSuccess": True, "Resources": ["C:\\x.exe"]})

    history = defender.scan_history(ps=ps)
    assert history[0]["name"] == "PUA:Win32/Foo"
    assert history[0]["handled"] == "yes"


def test_a_scan_refuses_to_start_without_defender(monkeypatch):
    """Never start a real Defender scan from a unit test, on any machine."""
    monkeypatch.setattr(defender, "is_windows", lambda: False)
    scan = defender.DefenderScan()
    assert scan.start("quick") is False
    assert "not Windows" in scan.error


def test_removal_needs_a_named_threat():
    assert defender.remove_threat("")["ok"] is False


# -- persistence scan --------------------------------------------------------
def _sources(tmp_path, **kwargs):
    defaults = dict(profile=tmp_path / "profile", program_data=tmp_path / "programdata",
                    is_windows=False, now=lambda: datetime(2026, 12, 13, 9, 0))
    defaults.update(kwargs)
    return Sources(**defaults)


def test_a_run_key_pointing_at_temp_is_high_risk(tmp_path):
    sources = _sources(tmp_path, run_keys=lambda: [{
        "hive": "HKCU", "key": r"Software\Microsoft\Windows\CurrentVersion\Run",
        "name": "Updater", "value": r"C:\Users\p\AppData\Local\Temp\upd.exe"}])
    findings = check_startup_entries(sources)
    assert findings[0].risk == "high"
    assert "starts with Windows" in findings[0].sentence


def test_a_plain_run_key_is_reported_as_information(tmp_path):
    sources = _sources(tmp_path, run_keys=lambda: [{
        "hive": "HKLM", "key": "Run", "name": "OneDrive",
        "value": r"C:\Program Files\OneDrive\OneDrive.exe"}])
    assert check_startup_entries(sources)[0].risk == "info"


def test_startup_folder_items_are_reported_and_removable(tmp_path):
    folder = (tmp_path / "profile" / "AppData" / "Roaming" / "Microsoft" / "Windows"
              / "Start Menu" / "Programs" / "Startup")
    folder.mkdir(parents=True)
    (folder / "weird.lnk").write_text("x")
    (folder / "desktop.ini").write_text("x")
    findings = check_startup_entries(_sources(tmp_path))
    assert [item.location for item in findings] == [str(folder / "weird.lnk")]
    assert findings[0].removable is True


def test_recent_executables_are_found_and_old_ones_are_not(tmp_path):
    downloads = tmp_path / "profile" / "Downloads"
    downloads.mkdir(parents=True)
    fresh = downloads / "setup.exe"
    fresh.write_text("MZ")
    old = downloads / "old.exe"
    old.write_text("MZ")
    past = (datetime(2026, 11, 1, 9, 0)).timestamp()
    import os

    os.utime(old, (past, past))
    findings = check_recent_files(_sources(tmp_path))
    assert [Path(item.location).name for item in findings] == ["setup.exe"]


def test_an_unsigned_executable_in_temp_is_high_risk(tmp_path):
    temp = tmp_path / "profile" / "AppData" / "Local" / "Temp"
    temp.mkdir(parents=True)
    (temp / "tool.exe").write_text("MZ")
    findings = check_recent_files(_sources(tmp_path, is_windows=True,
                                          signature=lambda path: "NotSigned"))
    assert findings[0].risk == "high"
    assert "Its signature is NotSigned" in findings[0].sentence


def test_a_recently_created_task_in_temp_is_high_risk(tmp_path):
    text = ("TaskName,Task To Run,Status,Created On\n"
            '"\\Acme\\Update","C:\\Users\\p\\AppData\\Local\\Temp\\u.exe",Ready,"13-12-2026"\n'
            '"\\Microsoft\\OneDrive","C:\\Program Files\\OneDrive.exe",Ready,"01-01-2024"\n')
    findings = check_scheduled_tasks(_sources(tmp_path, scheduled_tasks=lambda: text))
    assert [item.location for item in findings] == ["\\Acme\\Update"]
    assert findings[0].risk == "high"
    assert "created on 13-12-2026" in findings[0].sentence


def test_listeners_name_the_program_or_say_they_cannot(tmp_path):
    text = ("  TCP    0.0.0.0:445      0.0.0.0:0      LISTENING     4\n"
            "  TCP    127.0.0.1:8080   0.0.0.0:0      LISTENING     991\n"
            "  TCP    0.0.0.0:9000     0.0.0.0:0      LISTENING     992\n")
    sources = _sources(tmp_path, listeners=lambda: text,
                       process_names=lambda pids: {"991": "python.exe",
                                                   "992": "temp_server.exe"})
    findings = check_listeners(sources)
    assert len(findings) == 1
    assert "temporary folder" in findings[0].sentence
    assert findings[0].risk == "high"


def test_an_unnamed_listener_is_medium_risk(tmp_path):
    text = "  TCP    0.0.0.0:9000     0.0.0.0:0      LISTENING     992\n"
    findings = check_listeners(_sources(tmp_path, listeners=lambda: text,
                                        process_names=lambda pids: {}))
    assert findings[0].risk == "medium"
    assert "could not name" in findings[0].sentence


def test_hosts_entries_that_redirect_names_are_flagged(tmp_path):
    hosts = tmp_path / "System32" / "drivers" / "etc" / "hosts"
    hosts.parent.mkdir(parents=True)
    hosts.write_text("127.0.0.1 localhost\n203.0.113.9 bank.example\n")
    findings = check_hosts_file(_sources(tmp_path))
    assert findings and findings[0].risk == "medium"
    assert "1 of them" in findings[0].sentence


def test_a_recent_browser_extension_is_listed(tmp_path):
    profile = tmp_path / "profile" / "AppData" / "Local" / "Google" / "Chrome" / "User Data" / "Default"
    extension = profile / "Extensions" / "abcdefghijklmnop" / "1.0"
    extension.mkdir(parents=True)
    (extension / "manifest.json").write_text(json.dumps({"name": "Super Saver"}))
    findings = check_browser_extensions(_sources(tmp_path))
    assert findings and "Super Saver" in findings[0].sentence


def test_a_scan_names_what_it_skipped_and_writes_an_audit_log(tmp_path):
    audit = tmp_path / "audit.jsonl"
    report = PcScan(_sources(tmp_path)).run(audit_path=audit)
    assert report.stopped is False
    assert any("not Windows" in item for item in report.checks_skipped)
    assert "recent executables and scripts" in report.checks_run
    assert "Nothing here was removed" in report.render()
    assert audit.is_file()


def test_a_scan_stops_between_checks(tmp_path):
    scan = PcScan(_sources(tmp_path))
    scan.stop()
    report = scan.run()
    assert report.stopped is True
    assert report.checks_run == []


def test_quarantine_moves_a_file_and_puts_it_back(tmp_path):
    target = tmp_path / "Downloads" / "thing.exe"
    target.parent.mkdir(parents=True)
    target.write_text("MZ")
    store = Quarantine(tmp_path / "quarantine")
    entry = store.add(str(target))
    assert not target.exists()
    assert Path(entry.stored).is_file()
    assert store.entries()[0].original == str(target)
    store.restore(entry.entry_id)
    assert target.is_file()
    assert store.entries() == []


def test_a_report_sorts_the_worst_first():
    report = ScanReport(findings=[
        Finding("file", "low one", "/a", "low"),
        Finding("file", "bad one", "/b", "high"),
    ])
    text = report.render()
    assert text.index("bad one") < text.index("low one")
