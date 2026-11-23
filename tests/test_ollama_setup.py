from app.intelligence.ollama_setup import build_pull_command
from app.intelligence.providers import DEFAULT_OLLAMA_MODEL


def test_ollama_pull_command_is_fixed_and_shell_free():
    command = build_pull_command(r"C:\\Program Files\\Ollama\\ollama.exe")
    assert command == [
        r"C:\\Program Files\\Ollama\\ollama.exe",
        "pull",
        DEFAULT_OLLAMA_MODEL,
    ]
    assert all(isinstance(part, str) for part in command)
    assert "&&" not in " ".join(command)
    assert "|" not in " ".join(command)
