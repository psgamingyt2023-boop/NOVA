import pytest

from nova_cloud.workspace_tools import WorkspaceToolError, execute_workspace_step


def test_typed_workspace_tool_creates_project_without_execution(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_WORKSPACE_DB_PATH", str(tmp_path / "workspace.sqlite3"))
    result = execute_workspace_step("owner-a", {
        "tool": "create_code_project",
        "arguments": {
            "project_name": "typed-demo",
            "language": "python",
            "description": "A typed capability test.",
            "features": ["Readable starter"],
        },
    })
    assert result["tool"] == "create_code_project"
    assert result["project_name"] == "typed-demo"
    assert result["file_count"] == 5
    assert result["static_validation"]["passed"] is True
    assert result["static_validation"]["checked_file_count"] == 4
    assert result["execution_enabled"] is False
    assert "No code was run" in result["notice"]


def test_javascript_and_html_scaffolds_receive_format_checks(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_WORKSPACE_DB_PATH", str(tmp_path / "workspace.sqlite3"))
    javascript = execute_workspace_step("owner-a", {
        "tool": "create_code_project",
        "arguments": {"project_name": "js-demo", "language": "javascript", "description": "A JS demo."},
    })
    html = execute_workspace_step("owner-a", {
        "tool": "create_code_project",
        "arguments": {"project_name": "html-demo", "language": "html", "description": "An HTML demo."},
    })
    assert javascript["static_validation"]["passed"] is True
    assert any(check["kind"] == "json_syntax" for check in javascript["static_validation"]["checks"])
    assert html["static_validation"]["passed"] is True
    assert any(check["kind"] == "html_parse" for check in html["static_validation"]["checks"])


def test_typed_workspace_tool_rejects_unimplemented_capability():
    with pytest.raises(WorkspaceToolError, match="not implemented"):
        execute_workspace_step("owner-a", {"tool": "run_project_tests", "arguments": {"project_name": "demo"}})


def test_typed_workspace_tool_rejects_unexpected_arguments():
    with pytest.raises(WorkspaceToolError):
        execute_workspace_step("owner-a", {
            "tool": "create_code_project",
            "arguments": {
                "project_name": "demo",
                "language": "python",
                "description": "A demo.",
                "shell_command": "echo unsafe",
            },
        })
