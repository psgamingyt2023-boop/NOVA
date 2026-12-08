"""Build-time public Firebase application configuration.

The CI workflow generates app.core._build_config for packaged releases.
Local development can provide the same values through environment variables.
These identifiers are not user credentials; user refresh tokens remain in the OS vault.
"""
import os

try:
    from app.core._build_config import (
        FIREBASE_API_KEY as _BUILT_FIREBASE_API_KEY,
        FIREBASE_PROJECT_ID as _BUILT_FIREBASE_PROJECT_ID,
        GOOGLE_CLIENT_ID as _BUILT_GOOGLE_CLIENT_ID,
    )
except ImportError:
    _BUILT_FIREBASE_API_KEY = ""
    _BUILT_FIREBASE_PROJECT_ID = ""
    _BUILT_GOOGLE_CLIENT_ID = ""


def get_firebase_config():
    """Return the shared public Firebase/OAuth config for this NOVA build."""
    return {
        "api_key": (os.getenv("NOVA_FIREBASE_API_KEY", "").strip()
                    or _BUILT_FIREBASE_API_KEY.strip()),
        "project_id": (os.getenv("NOVA_FIREBASE_PROJECT_ID", "").strip()
                       or _BUILT_FIREBASE_PROJECT_ID.strip()),
        "google_client_id": (os.getenv("NOVA_GOOGLE_CLIENT_ID", "").strip()
                             or _BUILT_GOOGLE_CLIENT_ID.strip()),
    }
