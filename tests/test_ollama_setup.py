from app.intelligence.ollama_setup import build_pull_command
from app.intelligence.providers import DEFAULT_OLLAMA_MODEL


def test_ollama_pull_command_is_fixed_and_shell_free():
    executable = r"C:\Program Files\Ollama\ollama.exe"
    command = build_pull_command(executable)
    assert command == [executable, "pull", DEFAULT_OLLAMA_MODEL]
    assert all(isinstance(part, str) for part in command)
    assert "&&" not in " ".join(command)
    assert "|" not in " ".join(command)
