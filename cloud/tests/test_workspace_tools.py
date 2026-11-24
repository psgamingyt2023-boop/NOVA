import pytest

from nova_cloud.workspace_tools import WorkspaceToolError, execute_workspace_step


def test_typed_workspace_tool_creates_project_without_execution(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_WORKSPACE_DB_PATH", str(tmp_path / "workspace.sqlite3"))
    result = execute_workspace_step(
        "owner-a",
        {
            "tool": "create_code_project",
            "arguments": {
                "project_name": "typed-demo",
                "language": "python",
                "description": "A typed capability test.",
                "features": ["Readable starter"],
            },
        },
    )
    assert result["tool"] == "create_code_project"
    assert result["project_name"] == "typed-demo"
    assert result["file_count"] == 5
    assert result["execution_enabled"] is False
    assert "No code was run" in result["notice"]


def test_typed_workspace_tool_rejects_unimplemented_capability():
    with pytest.raises(WorkspaceToolError, match="not implemented"):
        execute_workspace_step("owner-a", {"tool": "run_project_tests", "arguments": {"project_name": "demo"}})


def test_typed_workspace_tool_rejects_unexpected_arguments():
    with pytest.raises(WorkspaceToolError):
        execute_workspace_step(
            "owner-a",
            {
                "tool": "create_code_project",
                "arguments": {
                    "project_name": "demo",
                    "language": "python",
                    "description": "A demo.",
                    "shell_command": "echo unsafe",
                },
            },
        )
