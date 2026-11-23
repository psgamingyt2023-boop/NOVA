"""Authentication for NOVA Cloud.

Production accepts short-lived OIDC access tokens only. The static bearer token
is a local-development escape hatch and is disabled in production.
"""
from functools import lru_cache
import hmac
import os
from urllib.parse import urlsplit

import jwt
from jwt import InvalidTokenError, PyJWKClient


class AuthenticationConfigurationError(RuntimeError):
    """Raised when the service has no safe authentication configuration."""


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> PyJWKClient:
    return PyJWKClient(url, cache_jwk_set=True, lifespan=300)


def authenticate_bearer(token: str) -> dict:
    """Validate a user token and return a minimal stable identity."""
    issuer = os.getenv("NOVA_OIDC_ISSUER", "").strip()
    audience = os.getenv("NOVA_OIDC_AUDIENCE", "").strip()
    jwks_url = os.getenv("NOVA_OIDC_JWKS_URL", "").strip()
    oidc_values = (issuer, audience, jwks_url)

    if any(oidc_values):
        if not all(oidc_values):
            raise AuthenticationConfigurationError("OIDC authentication is incompletely configured.")
        issuer_parts = urlsplit(issuer)
        jwks_parts = urlsplit(jwks_url)
        if (
            issuer_parts.scheme != "https" or not issuer_parts.hostname
            or issuer_parts.username or issuer_parts.password
            or jwks_parts.scheme != "https" or not jwks_parts.hostname
            or jwks_parts.username or jwks_parts.password
        ):
            raise AuthenticationConfigurationError("OIDC issuer and JWKS endpoints must use HTTPS.")
        if not token or len(token) > 16384:
            raise InvalidTokenError("Invalid access token.")
        signing_key = _jwks_client(jwks_url).get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=["RS256"],
            audience=audience,
            issuer=issuer,
            options={"require": ["exp", "iat", "sub"]},
            leeway=30,
        )
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject or len(subject) > 255:
            raise InvalidTokenError("Invalid subject.")
        return {"sub": subject, "auth_mode": "oidc"}

    if os.getenv("NOVA_ENV", "development").strip().lower() == "production":
        raise AuthenticationConfigurationError("Production requires OIDC user authentication.")

    expected = os.getenv("NOVA_CLOUD_ACCESS_TOKEN", "").strip()
    if len(expected) < 32:
        raise AuthenticationConfigurationError("Development access token is not configured.")
    if not token or not hmac.compare_digest(token, expected):
        raise InvalidTokenError("Invalid development token.")
    return {"sub": "development-user", "auth_mode": "development"}
