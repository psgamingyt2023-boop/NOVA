import uuid

import pytest

from nova_cloud.sandbox_contract import (
    SandboxRequestError,
    SandboxUnavailable,
    require_sandbox,
    sandbox_status,
    validate_execution_request,
)


def valid_request():
    return {
        "project_id": str(uuid.uuid4()),
        "profile": "test_suite",
        "timeout_seconds": 120,
        "memory_mib": 512,
        "cpu_millicores": 500,
        "process_count": 32,
        "workspace_bytes": 10 * 1024 * 1024,
        "network": "disabled",
    }


def test_sandbox_is_explicitly_unavailable_and_execution_disabled():
    status = sandbox_status()
    assert status["available"] is False
    assert status["execution_enabled"] is False
    assert status["backend"] is None
    assert "no host credentials" in " ".join(status["required_controls"]).lower()


def test_request_validation_returns_bounded_non_executable_contract():
    normalized = validate_execution_request(valid_request())
    assert normalized["profile"] == "test_suite"
    assert normalized["network"] == "disabled"
    assert normalized["execution_enabled"] is False


@pytest.mark.parametrize("field,value", [
    ("timeout_seconds", 301),
    ("memory_mib", 1025),
    ("cpu_millicores", 1001),
    ("process_count", 65),
    ("workspace_bytes", 100 * 1024 * 1024 + 1),
    ("timeout_seconds", True),
])
def test_request_rejects_resource_limit_violations(field, value):
    request = valid_request()
    request[field] = value
    with pytest.raises(SandboxRequestError):
        validate_execution_request(request)


def test_request_rejects_arbitrary_commands_and_unknown_keys():
    request = valid_request()
    request["command"] = "python main.py"
    with pytest.raises(SandboxRequestError):
        validate_execution_request(request)


def test_request_rejects_network_access_and_unapproved_profiles():
    request = valid_request()
    request["network"] = "enabled"
    with pytest.raises(SandboxRequestError):
        validate_execution_request(request)

    request = valid_request()
    request["profile"] = "arbitrary_shell"
    with pytest.raises(SandboxRequestError):
        validate_execution_request(request)


def test_execution_stays_disabled_even_if_environment_is_set(monkeypatch):
    monkeypatch.setenv("NOVA_SANDBOX_ENABLED", "true")
    with pytest.raises(SandboxUnavailable):
        require_sandbox()
