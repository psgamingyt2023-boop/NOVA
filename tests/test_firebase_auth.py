import base64
import hashlib

from app.core import firebase_auth


def test_pkce_challenge_is_s256_of_verifier():
    verifier, challenge = firebase_auth.create_pkce_pair()
    expected = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")
    assert challenge == expected
    assert len(verifier) >= 43


def test_pkce_pairs_are_unique():
    assert firebase_auth.create_pkce_pair() != firebase_auth.create_pkce_pair()


def test_refresh_session_rotates_refresh_token(monkeypatch):
    monkeypatch.setattr(firebase_auth, "get_secret", lambda name: "old-refresh")
    saved = {}
    monkeypatch.setattr(
        firebase_auth,
        "_post_form",
        lambda url, values: {
            "id_token": "fresh-id",
            "refresh_token": "new-refresh",
            "user_id": "firebase-uid",
            "expires_in": "3600",
        },
    )
    monkeypatch.setattr(
        firebase_auth,
        "_post_json",
        lambda url, payload: {
            "users": [{"email": "nova@example.test", "displayName": "NOVA User"}]
        },
    )
    monkeypatch.setattr(
        firebase_auth, "set_secret",
        lambda name, value: saved.update({name: value}),
    )
    user = firebase_auth.refresh_firebase_session("firebase-web-key")
    assert user.uid == "firebase-uid"
    assert user.email == "nova@example.test"
    assert user.display_name == "NOVA User"
    assert user.id_token == "fresh-id"
    assert saved["FIREBASE_REFRESH_TOKEN"] == "new-refresh"


def test_refresh_session_requires_saved_token(monkeypatch):
    monkeypatch.setattr(firebase_auth, "get_secret", lambda name: None)
    try:
        firebase_auth.refresh_firebase_session("firebase-web-key")
    except RuntimeError as error:
        assert "No saved Firebase session" in str(error)
    else:
        raise AssertionError("missing refresh token must fail clearly")



def test_firebase_id_token_is_cached(monkeypatch):
    firebase_auth._cache_id_token("cached-id", 3600)
    monkeypatch.setattr(
        firebase_auth, "refresh_firebase_session",
        lambda api_key: (_ for _ in ()).throw(AssertionError("should use cache")),
    )
    assert firebase_auth.get_firebase_id_token() == "cached-id"
