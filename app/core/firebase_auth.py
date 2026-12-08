"""Google OAuth PKCE sign-in backed by Firebase Authentication (desktop flow).

No client secret or service-account key is used. OAuth is performed in the system
browser with a loopback callback; Firebase exchanges the Google ID token for a
Firebase session. The caller supplies the Firebase Web API key and OAuth Desktop
client ID from their own Firebase/Google project.
"""
import base64
import hashlib
import json
import secrets
import time
import urllib.parse
import urllib.request
from urllib.error import HTTPError
from dataclasses import dataclass, field
from threading import Lock
from threading import Event
from http.server import BaseHTTPRequestHandler, HTTPServer

from app.core.credentials import get_secret, set_secret

_SESSION_LOCK = Lock()
_SESSION_ID_TOKEN = ""
_SESSION_VALID_UNTIL = 0.0


def _cache_id_token(token: str, expires_in: int):
    global _SESSION_ID_TOKEN, _SESSION_VALID_UNTIL
    with _SESSION_LOCK:
        _SESSION_ID_TOKEN = token
        _SESSION_VALID_UNTIL = time.monotonic() + max(60, int(expires_in) - 120)


GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
FIREBASE_IDP_URL = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithIdp"


def create_pkce_pair():
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _post_form(url, values, timeout=8):
    body = urllib.parse.urlencode(values).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read(1_000_000).decode("utf-8"))
    except HTTPError as error:
        detail = _http_error_detail(error)
        raise RuntimeError(f"Google OAuth token exchange failed (HTTP {error.code}): {detail}") from None


def _post_json(url, payload, timeout=8):
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Accept": "application/json",
    }, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read(1_000_000).decode("utf-8"))
    except HTTPError as error:
        detail = _http_error_detail(error)
        raise RuntimeError(f"Firebase sign-in exchange failed (HTTP {error.code}): {detail}") from None


def _http_error_detail(error):
    """Extract provider error code and description without logging request credentials."""
    try:
        payload = json.loads(error.read(64_000).decode("utf-8", errors="replace"))
        provider_error = payload.get("error")
        details = []
        if isinstance(provider_error, dict):
            message = provider_error.get("message") or provider_error.get("status")
            if message:
                details.append(str(message))
        elif isinstance(provider_error, str) and provider_error:
            details.append(provider_error)
        description = payload.get("error_description")
        if description and str(description) not in details:
            details.append(str(description))
        if details:
            detail = ": ".join(details)
            lowered = detail.casefold()
            if "client_secret" in lowered and any(
                marker in lowered for marker in ("missing", "required", "invalid")
            ):
                return (
                    "Google rejected this OAuth client because it requires a client secret. "
                    "NOVA is a native Windows desktop app and intentionally uses PKCE without "
                    "embedding a client secret. In Google Cloud Console, create or select an "
                    "OAuth 2.0 Client ID with application type Desktop app, then update the "
                    "NOVA_GOOGLE_CLIENT_ID repository variable and rebuild the installer. "
                    "Do not paste a Web application client secret into NOVA."
                )
            if "invalid_client" in lowered:
                return (
                    "Google rejected the configured OAuth client ID. Check that "
                    "NOVA_GOOGLE_CLIENT_ID is the ID of an OAuth 2.0 Desktop app client "
                    "(not a Web application client), then rebuild the installer."
                )
            return detail[:700]
    except Exception:
        pass
    return str(error.reason or "The provider rejected the request")[:200]


@dataclass(frozen=True)
class FirebaseUser:
    uid: str
    email: str
    display_name: str
    expires_in: int
    id_token: str = field(repr=False)


class _CallbackServer(HTTPServer):
    allow_reuse_address = True


def google_sign_in(firebase_api_key: str, desktop_client_id: str, timeout=180, cancel_event=None) -> FirebaseUser:
    """Complete Google PKCE login and Firebase signInWithIdp; persist refresh token securely."""
    api_key = str(firebase_api_key or "").strip()
    client_id = str(desktop_client_id or "").strip()
    if not api_key or not client_id.endswith(".apps.googleusercontent.com"):
        raise ValueError("Firebase Web API key and Google OAuth Desktop client ID are required.")

    verifier, challenge = create_pkce_pair()
    state = secrets.token_urlsafe(32)
    callback = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/oauth2callback":
                self.send_error(404)
                return
            params = urllib.parse.parse_qs(parsed.query)
            callback["state"] = (params.get("state") or [""])[0]
            callback["code"] = (params.get("code") or [""])[0]
            callback["error"] = (params.get("error") or [""])[0]
            body = (
                "<!doctype html><meta charset=utf-8><title>NOVA sign-in</title>"
                "<h2>Sign-in response received</h2><p>You can close this window and return to NOVA.</p>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            return

    server = _CallbackServer(("127.0.0.1", 0), Handler)
    server.timeout = 1
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/oauth2callback"
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "access_type": "offline",
        "prompt": "select_account",
    }
    auth_url = GOOGLE_AUTH_URL + "?" + urllib.parse.urlencode(params)
    try:
        import webbrowser
        if not webbrowser.open(auth_url, new=1, autoraise=True):
            raise RuntimeError("NOVA could not open the system browser for Google sign-in.")
        deadline = time.monotonic() + max(30, int(timeout))
        while time.monotonic() < deadline and not callback:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Google sign-in cancelled.")
            server.handle_request()
        if not callback:
            raise TimeoutError("Google sign-in timed out. Please try again.")
    finally:
        server.server_close()

    if callback.get("error"):
        raise RuntimeError("Google sign-in was cancelled or denied: " + callback["error"])
    if not secrets.compare_digest(callback.get("state", ""), state):
        raise RuntimeError("Google sign-in state validation failed. Please try again.")
    code = callback.get("code", "")
    if not code:
        raise RuntimeError("Google did not return an authorization code.")

    token = _post_form(GOOGLE_TOKEN_URL, {
        "client_id": client_id,
        "code": code,
        "code_verifier": verifier,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    })
    google_id_token = token.get("id_token")
    if not google_id_token:
        raise RuntimeError("Google sign-in did not return an ID token.")

    firebase = _post_json(FIREBASE_IDP_URL + "?key=" + urllib.parse.quote(api_key), {
        "postBody": urllib.parse.urlencode({
            "id_token": google_id_token,
            "providerId": "google.com",
        }),
        "requestUri": redirect_uri,
        "returnIdpCredential": False,
        "returnSecureToken": True,
    })
    refresh_token = firebase.get("refreshToken")
    firebase_id_token = firebase.get("idToken")
    if not refresh_token or not firebase.get("localId") or not firebase_id_token:
        raise RuntimeError("Firebase Authentication did not return a valid user session.")
    set_secret("FIREBASE_REFRESH_TOKEN", refresh_token)
    set_secret("FIREBASE_WEB_API_KEY", api_key)
    expires_in = int(firebase.get("expiresIn") or 3600)
    _cache_id_token(str(firebase_id_token), expires_in)
    return FirebaseUser(
        uid=str(firebase["localId"]),
        email=str(firebase.get("email") or ""),
        display_name=str(firebase.get("displayName") or ""),
        expires_in=expires_in,
        id_token=str(firebase_id_token),
    )

def refresh_firebase_session(firebase_api_key: str) -> FirebaseUser:
    """Restore an existing Firebase session using its OS-vault refresh token."""
    api_key = str(firebase_api_key or "").strip()
    refresh_token = get_secret("FIREBASE_REFRESH_TOKEN")
    if not api_key or not refresh_token:
        raise RuntimeError("No saved Firebase session is available.")
    token = _post_form(
        "https://securetoken.googleapis.com/v1/token?key=" + urllib.parse.quote(api_key),
        {"grant_type": "refresh_token", "refresh_token": refresh_token},
    )
    id_token = token.get("id_token")
    rotated_refresh = token.get("refresh_token")
    uid = token.get("user_id")
    if not id_token or not rotated_refresh or not uid:
        raise RuntimeError("Firebase could not restore the saved session.")
    set_secret("FIREBASE_REFRESH_TOKEN", rotated_refresh)
    set_secret("FIREBASE_WEB_API_KEY", api_key)
    expires_in = int(token.get("expires_in") or 3600)
    _cache_id_token(str(id_token), expires_in)
    account = _post_json(
        "https://identitytoolkit.googleapis.com/v1/accounts:lookup?key="
        + urllib.parse.quote(api_key),
        {"idToken": id_token},
    )
    users = account.get("users") or []
    profile = users[0] if users else {}
    return FirebaseUser(
        uid=str(uid),
        email=str(profile.get("email") or ""),
        display_name=str(profile.get("displayName") or ""),
        expires_in=expires_in,
        id_token=str(id_token),
    )


def get_firebase_id_token() -> str:
    """Return a cached short-lived Firebase ID token, refreshing it when needed."""
    with _SESSION_LOCK:
        if _SESSION_ID_TOKEN and time.monotonic() < _SESSION_VALID_UNTIL:
            return _SESSION_ID_TOKEN
    api_key = get_secret("FIREBASE_WEB_API_KEY")
    if not api_key:
        raise RuntimeError("Firebase is not connected. Sign in with Google first.")
    return refresh_firebase_session(api_key).id_token
