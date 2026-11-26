"""Fail-closed contract for a future isolated project runner.

This module defines request limits and reports readiness. It deliberately does
not launch containers, subprocesses, scripts, or generated project files.
Execution stays disabled until a separately reviewed isolation backend exists.
"""
from __future__ import annotations

import uuid


EXECUTION_ENABLED = False
MAX_TIMEOUT_SECONDS = 300
MAX_MEMORY_MIB = 1024
MAX_CPU_MILLICORES = 1000
MAX_PROCESS_COUNT = 64
MAX_WORKSPACE_BYTES = 100 * 1024 * 1024
ALLOWED_PROFILES = frozenset({"static_checks", "test_suite", "build"})


class SandboxUnavailable(RuntimeError):
    """Raised when project execution is requested without a reviewed sandbox."""


class SandboxRequestError(ValueError):
    """Raised when a bounded sandbox request is malformed or exceeds policy."""


def sandbox_status() -> dict:
    """Return an honest capability report; configuration cannot enable execution."""
    return {
        "available": False,
        "execution_enabled": False,
        "backend": None,
        "reason": (
            "No independently reviewed isolated execution backend is configured. "
            "Generated project code remains unexecuted."
        ),
        "required_controls": [
            "ephemeral microVM or equivalently strong isolation boundary",
            "non-root identity and no privilege escalation",
            "read-only base filesystem",
            "no host filesystem mounts",
            "no host credentials or host secrets",
            "network disabled by default",
            "CPU, memory, process, disk and wall-clock limits",
            "bounded logs and forced teardown after completion or timeout",
            "per-task isolation and verified cleanup",
        ],
    }


def validate_execution_request(request: dict) -> dict:
    """Validate a future execution request without executing or scheduling it.

    The request selects a reviewed command profile, never an arbitrary command
    string. Resource ceilings are enforced here before a backend is introduced.
    """
    required = {
        "project_id",
        "profile",
        "timeout_seconds",
        "memory_mib",
        "cpu_millicores",
        "process_count",
        "workspace_bytes",
        "network",
    }
    if not isinstance(request, dict) or set(request) != required:
        raise SandboxRequestError("Sandbox request has an invalid structure.")

    project_id = request["project_id"]
    try:
        normalized_id = str(uuid.UUID(project_id))
    except (TypeError, ValueError, AttributeError) as error:
        raise SandboxRequestError("A valid project identifier is required.") from error
    if normalized_id != project_id.lower():
        raise SandboxRequestError("Project identifier must use canonical UUID form.")

    profile = request["profile"]
    if not isinstance(profile, str) or profile not in ALLOWED_PROFILES:
        raise SandboxRequestError("The requested execution profile is not allowlisted.")

    limits = {
        "timeout_seconds": (request["timeout_seconds"], 1, MAX_TIMEOUT_SECONDS),
        "memory_mib": (request["memory_mib"], 64, MAX_MEMORY_MIB),
        "cpu_millicores": (request["cpu_millicores"], 100, MAX_CPU_MILLICORES),
        "process_count": (request["process_count"], 1, MAX_PROCESS_COUNT),
        "workspace_bytes": (request["workspace_bytes"], 1, MAX_WORKSPACE_BYTES),
    }
    normalized = {}
    for name, (value, minimum, maximum) in limits.items():
        if type(value) is not int or not minimum <= value <= maximum:
            raise SandboxRequestError(
                f"{name} must be an integer between {minimum} and {maximum}."
            )
        normalized[name] = value

    if request["network"] != "disabled":
        raise SandboxRequestError("Project execution requests must disable network access.")

    return {
        "project_id": normalized_id,
        "profile": profile,
        **normalized,
        "network": "disabled",
        "execution_enabled": False,
    }


def require_sandbox() -> None:
    """Fail closed: no environment variable or request can enable execution."""
    raise SandboxUnavailable(sandbox_status()["reason"])
