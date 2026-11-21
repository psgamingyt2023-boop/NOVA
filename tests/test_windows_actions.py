import pytest

from app.platform.windows_actions import parse_local_command


@pytest.mark.parametrize(("prompt", "expected"), [
    ("open notepad", "notepad"),
    ("Please launch calculator", "calculator"),
    ("open downloads", "downloads"),
    ("start task manager", "task manager"),
    ("open calc", "calculator"),
])
def test_allowlisted_command_parser(prompt, expected):
    assert parse_local_command(prompt) == expected


@pytest.mark.parametrize("prompt", [
    "delete all files",
    "run powershell",
    "open cmd and type format c",
    "open chrome",
    "shutdown",
])
def test_unknown_or_risky_commands_are_not_parsed(prompt):
    assert parse_local_command(prompt) is None
