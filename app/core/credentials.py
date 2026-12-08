"""Secure local credential access for NOVA.

On Windows, keyring uses the Windows Credential Manager backend. Environment
variables remain supported for development/CI. Secrets are never written to
QSettings, SQLite, logs, or repository files.
"""
import os

SERVICE_NAME = "NOVA"


def get_secret(name: str) -> str | None:
    """Read a development environment value or an OS-protected credential."""
    env_value = os.getenv(name, "").strip()
    if env_value:
        return env_value
    try:
        import keyring
        value = keyring.get_password(SERVICE_NAME, name)
    except Exception:
        return None
    return value.strip() if isinstance(value, str) and value.strip() else None


def set_secret(name: str, value: str) -> None:
    """Store a credential in the operating system credential vault."""
    if not name or not isinstance(value, str) or not value.strip():
        raise ValueError("A credential name and non-empty value are required.")
    try:
        import keyring
        keyring.set_password(SERVICE_NAME, name, value.strip())
    except Exception as error:
        raise RuntimeError(
            "NOVA could not access the Windows credential vault. "
            "Install the supported keyring backend and try again."
        ) from error


def delete_secret(name: str) -> None:
    """Delete a credential from the operating system credential vault."""
    try:
        import keyring
        keyring.delete_password(SERVICE_NAME, name)
    except Exception as error:
        # Missing credentials are already in the desired state.
        if "not found" not in str(error).casefold():
            raise RuntimeError("NOVA could not remove this credential.") from error
