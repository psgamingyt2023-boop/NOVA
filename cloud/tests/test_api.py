import os

from fastapi.testclient import TestClient

from nova_cloud.app import app

client = TestClient(app)


def setup_function():
    os.environ["NOVA_ENV"] = "development"
    os.environ["NOVA_CLOUD_ACCESS_TOKEN"] = "test-token-that-is-at-least-32-characters-long"
    os.environ.pop("AI_GATEWAY_API_KEY", None)
    os.environ.pop("NOVA_MODEL", None)


def test_health_is_public_and_does_not_expose_configuration():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "service": "nova-cloud",
        "version": "0.1.0",
        "status": "ok",
    }


def test_chat_requires_authentication():
    response = client.post(
        "/v1/chat",
        json={"messages": [{"role": "user", "content": "Hello"}]},
    )
    assert response.status_code == 401


def test_status_requires_authentication():
    response = client.get("/v1/status")
    assert response.status_code == 401


def test_status_reports_configuration_without_exposing_keys():
    response = client.get(
        "/v1/status",
        headers={"Authorization": "Bearer test-token-that-is-at-least-32-characters-long"},
    )
    assert response.status_code == 200
    assert response.json()["chat_configured"] is False
    assert "AI_GATEWAY_API_KEY" not in response.text


def test_chat_rejects_assistant_as_final_message():
    response = client.post(
        "/v1/chat",
        headers={"Authorization": "Bearer test-token-that-is-at-least-32-characters-long"},
        json={"messages": [{"role": "assistant", "content": "Hello"}]},
    )
    assert response.status_code == 422


def test_chat_rejects_oversized_history():
    response = client.post(
        "/v1/chat",
        headers={"Authorization": "Bearer test-token-that-is-at-least-32-characters-long"},
        json={"messages": [{"role": "user", "content": "x" * 12001}]},
    )
    assert response.status_code == 422


def test_chat_requires_gateway_configuration():
    response = client.post(
        "/v1/chat",
        headers={"Authorization": "Bearer test-token-that-is-at-least-32-characters-long"},
        json={"messages": [{"role": "user", "content": "Hello NOVA"}]},
    )
    assert response.status_code == 503
