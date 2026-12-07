import base64
import hashlib
from app.core.firebase_auth import create_pkce_pair


def test_pkce_challenge_is_s256_of_verifier():
    verifier, challenge = create_pkce_pair()
    expected = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")
    assert challenge == expected
    assert len(verifier) >= 43


def test_pkce_pairs_are_unique():
    assert create_pkce_pair() != create_pkce_pair()
