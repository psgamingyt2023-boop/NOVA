"""Typed cloud-workspace capability handlers.

Only capabilities with concrete, reviewed handlers are executable here. The
worker runtime invokes this registry only after checking a valid approved task
lease. It never accepts shell commands or executes generated project code.
"""
from nova_cloud.orchestrator import _validate_arguments
from nova_cloud.project_quality import inspect_project_files
from nova_cloud.project_templates import build_project_scaffold
from nova_cloud.workspace_store import create_project


class WorkspaceToolError(ValueError):
    """Raised when a requested workspace capability is unavailable or invalid."""


IMPLEMENTED_TOOLS = {"create_code_project"}


def execute_workspace_step(owner_sub: str, step: dict, idempotency_key: str | None = None) -> dict:
    if not isinstance(step, dict) or set(step) != {"tool", "arguments"}:
        raise WorkspaceToolError("Workspace tool request has an invalid structure.")
    tool = step["tool"]
    if tool not in IMPLEMENTED_TOOLS:
        raise WorkspaceToolError("This workspace capability is not implemented yet.")
    try:
        arguments = _validate_arguments(tool, step["arguments"], 1)
        manifest = build_project_scaffold({
            "project_name": arguments["project_name"],
            "language": arguments["language"],
            "description": arguments["description"],
            "features": arguments.get("features", []),
        })
        quality = inspect_project_files(manifest["files"])
        if not quality["passed"]:
            first_issue = quality["issues"][0]
            raise WorkspaceToolError(
                f"Generated project failed static validation in {first_issue['path']}: {first_issue['message']}"
            )
        project = create_project(owner_sub, {
            "project_name": manifest["project_name"],
            "files": manifest["files"],
        }, idempotency_key=idempotency_key)
    except (KeyError, TypeError, ValueError) as error:
        if isinstance(error, WorkspaceToolError):
            raise
        raise WorkspaceToolError(str(error)) from error

    return {
        "tool": tool,
        "project_id": project["id"],
        "project_name": project["project_name"],
        "file_count": project["file_count"],
        "total_bytes": project["total_bytes"],
        "static_validation": quality,
        "idempotent_replay": project.get("idempotent_replay", False),
        "execution_enabled": False,
        "notice": "Starter files passed static parsing and were stored. No code was run, no dependencies were installed, and no local computer was changed.",
    }
