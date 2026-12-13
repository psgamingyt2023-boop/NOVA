"""The safety floor must deny by default and never trust a prompt."""
import pytest

from app.platform import safety_policy as policy


ROOTS = ["/work/project"]


def test_paths_inside_a_work_root_are_allowed():
    verdict = policy.check_write("/work/project/app/main.py", ROOTS)
    assert verdict.allowed
    assert verdict.risk == policy.REVERSIBLE


def test_paths_outside_every_work_root_are_denied():
    verdict = policy.check_write("/work/other/main.py", ROOTS)
    assert verdict.denied
    assert "outside every declared work root" in verdict.reason


def test_no_declared_root_means_nothing_is_writable():
    assert policy.check_write("/work/project/a.py", []).denied


@pytest.mark.parametrize("path", [
    "/work/project/C:/Windows/System32/config/SAM",
    "/work/project/windows/system32/drivers/etc/hosts",
    "/work/project/Program Files/app/x.dll",
    "/work/project/boot/efi/bootmgfw.efi",
    "/work/project/drivers/nvlddmkm.sys",
])
def test_system_locations_are_denied_even_inside_a_root(path):
    assert policy.check_write(path, ROOTS).denied


def test_drive_roots_are_never_writable():
    for path in ("C:/", "C:\\", "D:/"):
        assert policy.check_write(path, ROOTS).denied


def test_registry_and_disk_commands_are_denied_outright():
    for command in (
        "reg add HKLM\\Software\\X /v Y /d Z",
        "reg delete HKLM\\Software\\X /f",
        "format C: /q",
        "diskpart",
        "bcdedit /set safeboot minimal",
        "clear-disk -Number 0",
        "netsh advfirewall set allprofiles state off",
        "Set-MpPreference -DisableRealtimeMonitoring $true",
        "vssadmin delete shadows /all",
        "shutdown /s /t 0",
        "takeown /f C:\\Windows",
        "rm -rf /",
    ):
        verdict = policy.check_command(command, ROOTS)
        assert verdict.denied, command
        assert verdict.risk == policy.DESTRUCTIVE


def test_destructive_actions_need_confirmation_with_the_target_shown():
    verdict = policy.check_command("del /f /q notes.txt", ROOTS)
    assert verdict.needs_confirmation
    assert verdict.risk == policy.DESTRUCTIVE
    assert verdict.target == "del /f /q notes.txt"


def test_commands_reaching_outside_the_roots_are_denied():
    assert policy.check_command("del /s C:\\Users\\Poorav", ROOTS).denied
    assert policy.check_command("copy /work/other/x.txt .", ROOTS).denied


def test_read_only_and_toolchain_commands_run_without_a_prompt():
    for command in ("dir", "git status", "python -m pytest -q", "npm test",
                    "tasklist", "systeminfo"):
        assert policy.check_command(command, ROOTS).allowed, command


def test_unknown_commands_fall_back_to_confirmation_not_execution():
    verdict = policy.check_command("powershell -c whoami", ROOTS)
    assert verdict.needs_confirmation


def test_empty_command_is_refused():
    assert policy.check_command("   ", ROOTS).denied


def test_work_root_for_reports_the_matching_root():
    assert str(policy.work_root_for("/work/project/x/y.py", ROOTS)).endswith("project")
    assert policy.work_root_for("/work/elsewhere/y.py", ROOTS) is None
