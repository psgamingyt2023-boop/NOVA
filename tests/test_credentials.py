import os
from unittest.mock import patch

from app.core import credentials


def test_environment_secret_takes_precedence():
    with patch.dict(os.environ, {"GEMINI_API_KEY": "env-secret"}):
        assert credentials.get_secret("GEMINI_API_KEY") == "env-secret"


def test_secret_falls_back_to_os_vault():
    with patch.dict(os.environ, {}, clear=True), patch(
        "keyring.get_password", return_value="vault-secret"
    ):
        assert credentials.get_secret("GEMINI_API_KEY") == "vault-secret"


def test_missing_keyring_is_a_safe_unconfigured_state():
    with patch.dict(os.environ, {}, clear=True), patch(
        "keyring.get_password", side_effect=RuntimeError("vault unavailable")
    ):
        assert credentials.get_secret("GEMINI_API_KEY") is None


def test_set_secret_rejects_empty_values():
    try:
        credentials.set_secret("GEMINI_API_KEY", " ")
    except ValueError:
        pass
    else:
        raise AssertionError("empty credentials must be rejected")
