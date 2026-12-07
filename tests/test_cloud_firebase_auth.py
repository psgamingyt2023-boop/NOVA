import pytest

from app.intelligence import cloud_deliveries


def test_cloud_config_uses_firebase_id_token_when_static_token_absent(monkeypatch):
    monkeypatch.setenv("NOVA_CLOUD_URL", "https://nova.example.test")
    monkeypatch.delenv("NOVA_CLOUD_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(
        "app.core.firebase_auth.get_firebase_id_token",
        lambda: "firebase-id-token-value",
    )
    assert cloud_deliveries._cloud_config() == (
        "https://nova.example.test", "firebase-id-token-value"
    )


def test_cloud_config_prefers_explicit_development_token(monkeypatch):
    monkeypatch.setenv("NOVA_CLOUD_URL", "https://nova.example.test")
    monkeypatch.setenv("NOVA_CLOUD_ACCESS_TOKEN", "d" * 48)
    monkeypatch.setattr(
        "app.core.firebase_auth.get_firebase_id_token",
        lambda: pytest.fail("Firebase token should not be requested"),
    )
    assert cloud_deliveries._cloud_config() == (
        "https://nova.example.test", "d" * 48
    )


def test_cloud_config_rejects_missing_cloud_url_and_auth(monkeypatch):
    monkeypatch.delenv("NOVA_CLOUD_URL", raising=False)
    monkeypatch.delenv("NOVA_CLOUD_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(
        "app.core.firebase_auth.get_firebase_id_token",
        lambda: (_ for _ in ()).throw(RuntimeError("not signed in")),
    )
    with pytest.raises(cloud_deliveries.CloudDeliveryError):
        cloud_deliveries._cloud_config()
