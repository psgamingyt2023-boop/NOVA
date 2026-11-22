from types import SimpleNamespace

from app.platform.command_policy import evaluate_command, command_argv, run_read_only_diagnostic


def test_read_only_diagnostics_are_recognized():
    assert evaluate_command("systeminfo").allowed
    assert evaluate_command("ipconfig /all").category == "read_only"
    assert evaluate_command("tasklist").allowed


def test_destructive_commands_are_blocked():
    for command in ("format C:", "diskpart", "bcdedit /delete", "del /s C:\\Users", "Remove-Item -Recurse C:\\"):
        decision = evaluate_command(command)
        assert not decision.allowed
        assert decision.category == "blocked"


def test_command_chaining_and_redirection_are_blocked():
    assert not evaluate_command("whoami & format C:").allowed
    assert not evaluate_command("systeminfo > report.txt").allowed


def test_unknown_commands_are_not_executed():
    decision = evaluate_command("winget install example")
    assert not decision.allowed
    assert decision.category == "not_allowlisted"


def test_empty_and_oversized_commands_are_rejected():
    assert not evaluate_command("").allowed
    assert not evaluate_command("x" * 501).allowed


def test_only_fixed_argument_vectors_are_created():
    assert command_argv("ipconfig /all") == ["ipconfig.exe", "/all"]
    assert command_argv("ipconfig /all & format C:") is None


def test_runner_uses_shell_false_and_fixed_arguments(monkeypatch):
    import app.platform.command_policy as policy
    monkeypatch.setattr(policy.sys, "platform", "win32")
    captured = {}
    def runner(argv, **kwargs):
        captured["argv"] = argv
        captured.update(kwargs)
        return SimpleNamespace(stdout="Windows diagnostic output", stderr="", returncode=0)
    output = run_read_only_diagnostic("hostname", runner=runner)
    assert output == "Windows diagnostic output"
    assert captured["argv"] == ["hostname.exe"]
    assert captured["shell"] is False
    assert captured["timeout"] == 20


def test_runner_never_receives_unapproved_shell_text():
    import pytest
    with pytest.raises(ValueError):
        run_read_only_diagnostic("format C:", runner=lambda *a, **k: pytest.fail("must not run"))
