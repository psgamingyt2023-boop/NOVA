from app.platform.command_policy import evaluate_command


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
