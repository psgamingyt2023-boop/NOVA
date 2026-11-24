import pytest
from jwt import InvalidTokenError

from nova_cloud import auth


def clear_jwks_cache():
    auth._jwks_client.cache_clear()


def test_development_token_is_accepted_only_outside_production(monkeypatch):
    clear_jwks_cache()
    monkeypatch.setenv("NOVA_ENV", "development")
    monkeypatch.setenv("NOVA_CLOUD_ACCESS_TOKEN", "d" * 48)
    monkeypatch.delenv("NOVA_OIDC_ISSUER", raising=False)
    monkeypatch.delenv("NOVA_OIDC_AUDIENCE", raising=False)
    monkeypatch.delenv("NOVA_OIDC_JWKS_URL", raising=False)

    assert auth.authenticate_bearer("d" * 48) == {
        "sub": "development-user",
        "auth_mode": "development",
    }
    with pytest.raises(InvalidTokenError):
        auth.authenticate_bearer("wrong")


def test_production_rejects_static_development_token(monkeypatch):
    clear_jwks_cache()
    monkeypatch.setenv("NOVA_ENV", "production")
    monkeypatch.setenv("NOVA_CLOUD_ACCESS_TOKEN", "d" * 48)
    monkeypatch.delenv("NOVA_OIDC_ISSUER", raising=False)
    monkeypatch.delenv("NOVA_OIDC_AUDIENCE", raising=False)
    monkeypatch.delenv("NOVA_OIDC_JWKS_URL", raising=False)

    with pytest.raises(auth.AuthenticationConfigurationError):
        auth.authenticate_bearer("d" * 48)


def test_partial_oidc_configuration_fails_closed(monkeypatch):
    clear_jwks_cache()
    monkeypatch.setenv("NOVA_ENV", "development")
    monkeypatch.setenv("NOVA_OIDC_ISSUER", "https://identity.example.test/")
    monkeypatch.delenv("NOVA_OIDC_AUDIENCE", raising=False)
    monkeypatch.delenv("NOVA_OIDC_JWKS_URL", raising=False)
    monkeypatch.setenv("NOVA_CLOUD_ACCESS_TOKEN", "d" * 48)

    with pytest.raises(auth.AuthenticationConfigurationError):
        auth.authenticate_bearer("d" * 48)


def test_oidc_token_is_validated_with_issuer_audience_and_rs256(monkeypatch):
    clear_jwks_cache()
    monkeypatch.setenv("NOVA_ENV", "production")
    monkeypatch.setenv("NOVA_OIDC_ISSUER", "https://identity.example.test/")
    monkeypatch.setenv("NOVA_OIDC_AUDIENCE", "nova-desktop")
    monkeypatch.setenv("NOVA_OIDC_JWKS_URL", "https://identity.example.test/.well-known/jwks.json")

    class FakeSigningKey:
        key = "public-key"

    class FakeJwksClient:
        def __init__(self, url, **kwargs):
            assert url == "https://identity.example.test/.well-known/jwks.json"

        def get_signing_key_from_jwt(self, token):
            assert token == "signed-user-token"
            return FakeSigningKey()

    def fake_decode(token, key, **kwargs):
        assert key == "public-key"
        assert kwargs["algorithms"] == ["RS256"]
        assert kwargs["audience"] == "nova-desktop"
        assert kwargs["issuer"] == "https://identity.example.test/"
        assert kwargs["options"]["require"] == ["exp", "iat", "sub"]
        return {"sub": "user-123", "iss": kwargs["issuer"], "aud": kwargs["audience"]}

    monkeypatch.setattr(auth, "PyJWKClient", FakeJwksClient)
    monkeypatch.setattr(auth.jwt, "decode", fake_decode)

    assert auth.authenticate_bearer("signed-user-token") == {
        "sub": "user-123",
        "auth_mode": "oidc",
    }
    clear_jwks_cache()


def test_oversized_oidc_token_is_rejected_before_jwks_lookup(monkeypatch):
    clear_jwks_cache()
    monkeypatch.setenv("NOVA_OIDC_ISSUER", "https://identity.example.test/")
    monkeypatch.setenv("NOVA_OIDC_AUDIENCE", "nova-desktop")
    monkeypatch.setenv("NOVA_OIDC_JWKS_URL", "https://identity.example.test/jwks.json")

    with pytest.raises(InvalidTokenError):
        auth.authenticate_bearer("x" * 16385)


def test_oidc_rejects_non_https_issuer_or_jwks(monkeypatch):
    monkeypatch.setenv("NOVA_OIDC_ISSUER", "http://identity.example.test/")
    monkeypatch.setenv("NOVA_OIDC_AUDIENCE", "nova-desktop")
    monkeypatch.setenv("NOVA_OIDC_JWKS_URL", "https://identity.example.test/jwks.json")
    with pytest.raises(auth.AuthenticationConfigurationError, match="must use HTTPS"):
        auth.authenticate_bearer("not-used")



def test_firebase_id_token_requires_auth_time_and_matching_project(monkeypatch):
    clear_jwks_cache()
    issuer = "https://securetoken.google.com/nova-test-project"
    jwks = "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com"
    monkeypatch.setenv("NOVA_ENV", "production")
    monkeypatch.setenv("NOVA_OIDC_ISSUER", issuer)
    monkeypatch.setenv("NOVA_OIDC_AUDIENCE", "nova-test-project")
    monkeypatch.setenv("NOVA_OIDC_JWKS_URL", jwks)
    monkeypatch.setattr(auth.time, "time", lambda: 2_000_000_000)

    class FakeSigningKey:
        key = "firebase-public-key"

    class FakeJwksClient:
        def __init__(self, url, **kwargs):
            assert url == jwks

        def get_signing_key_from_jwt(self, token):
            return FakeSigningKey()

    monkeypatch.setattr(auth, "PyJWKClient", FakeJwksClient)

    def decode_with_auth_time(token, key, **kwargs):
        assert kwargs["algorithms"] == ["RS256"]
        assert kwargs["audience"] == "nova-test-project"
        assert kwargs["issuer"] == issuer
        assert "auth_time" in kwargs["options"]["require"]
        return {"sub": "firebase-user-1", "auth_time": 1_999_999_900}

    monkeypatch.setattr(auth.jwt, "decode", decode_with_auth_time)
    assert auth.authenticate_bearer("firebase-id-token") == {
        "sub": "firebase-user-1",
        "auth_mode": "firebase",
    }

    def decode_without_auth_time(token, key, **kwargs):
        return {"sub": "firebase-user-1"}

    monkeypatch.setattr(auth.jwt, "decode", decode_without_auth_time)
    with pytest.raises(InvalidTokenError):
        auth.authenticate_bearer("firebase-id-token")
    clear_jwks_cache()


def test_firebase_issuer_and_audience_must_match(monkeypatch):
    clear_jwks_cache()
    monkeypatch.setenv("NOVA_OIDC_ISSUER", "https://securetoken.google.com/project-one")
    monkeypatch.setenv("NOVA_OIDC_AUDIENCE", "project-two")
    monkeypatch.setenv(
        "NOVA_OIDC_JWKS_URL",
        "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com",
    )
    with pytest.raises(auth.AuthenticationConfigurationError, match="must match exactly"):
        auth.authenticate_bearer("not-used")
