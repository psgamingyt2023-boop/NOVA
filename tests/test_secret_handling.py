"""A key NOVA holds must not be readable in anything NOVA writes.

These tests use a fake key whose text is unmistakable, then look for it in the
log, the audit log, the transcript and the diagnostics report. A test that only
checked the setter would miss the paths that actually leak.
"""
import logging
import os
from pathlib import Path

import pytest

from app.core import credentials, secret_guard

FAKE_KEY = "gsk_TESTONLY0000000000000000000000000000000000000000000000001234"
SHAPED_KEY = "sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


@pytest.fixture(autouse=True)
def clean_guard():
    secret_guard.forget_all()
    credentials.LAST_ERROR.clear()
    yield
    secret_guard.forget_all()
    credentials.LAST_ERROR.clear()


class FakeKeyring:
    def __init__(self):
        self.values = {}

    def set_password(self, service, name, value):
        self.values[(service, name)] = value

    def get_password(self, service, name):
        return self.values.get((service, name))

    def delete_password(self, service, name):
        if (service, name) not in self.values:
            raise KeyError("not found")
        del self.values[(service, name)]


@pytest.fixture()
def fake_keyring(monkeypatch):
    ring = FakeKeyring()
    monkeypatch.setattr(credentials, "_keyring", lambda: ring)
    return ring


def test_a_key_round_trips_through_the_credential_vault(fake_keyring, tmp_path, monkeypatch):
    monkeypatch.setattr(credentials, "credentials_dir", lambda: tmp_path)
    credentials.set_secret("GROQ_API_KEY", FAKE_KEY)
    assert credentials.get_secret("GROQ_API_KEY") == FAKE_KEY
    assert fake_keyring.values[("NOVA", "GROQ_API_KEY")] == FAKE_KEY
    credentials.delete_secret("GROQ_API_KEY")
    assert credentials.get_secret("GROQ_API_KEY") is None


def test_without_a_vault_it_encrypts_itself_and_never_writes_plain_text(tmp_path, monkeypatch):
    monkeypatch.setattr(credentials, "_keyring", lambda: None)
    monkeypatch.setattr(credentials, "credentials_dir", lambda: tmp_path)
    monkeypatch.setattr(credentials, "_dpapi_available", lambda: True)
    monkeypatch.setattr(credentials, "_dpapi_crypt",
                        lambda data, unprotect: data[::-1])       # stand-in for DPAPI
    credentials.set_secret("GEMINI_API_KEY", FAKE_KEY)
    sealed = (tmp_path / "GEMINI_API_KEY.bin").read_bytes()
    assert FAKE_KEY.encode() not in sealed, "the key was written in plain text"
    assert credentials.get_secret("GEMINI_API_KEY") == FAKE_KEY


def test_with_no_safe_store_it_refuses_rather_than_writing_a_file(tmp_path, monkeypatch):
    monkeypatch.setattr(credentials, "_keyring", lambda: None)
    monkeypatch.setattr(credentials, "credentials_dir", lambda: tmp_path)
    monkeypatch.setattr(credentials, "_dpapi_available", lambda: False)
    with pytest.raises(RuntimeError) as error:
        credentials.set_secret("GROQ_API_KEY", FAKE_KEY)
    assert "not saved" in str(error.value)
    assert list(tmp_path.iterdir()) == [], "a refused key left a file behind"


def test_a_key_that_cannot_be_decrypted_here_says_so_and_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(credentials, "_keyring", lambda: None)
    monkeypatch.setattr(credentials, "credentials_dir", lambda: tmp_path)
    monkeypatch.setattr(credentials, "_dpapi_available", lambda: True)

    def refuse(data, unprotect):
        raise OSError("DPAPI refused")

    monkeypatch.setattr(credentials, "_dpapi_crypt", refuse)
    (tmp_path / "GROQ_API_KEY.bin").write_bytes(b"c2VhbGVk")
    assert credentials.get_secret("GROQ_API_KEY") is None
    assert "this PC or this Windows account" in credentials.read_error("GROQ_API_KEY")
    assert "unreadable here" in credentials.describe("GROQ_API_KEY")

    from app.intelligence import providers

    monkeypatch.setattr(providers, "read_error",
                        lambda name: credentials.read_error(name))
    assert providers.provider_status()["groq_unreadable"] is True


def test_the_ui_may_show_only_the_last_four_characters(fake_keyring, monkeypatch):
    monkeypatch.setattr(credentials, "_dpapi_available", lambda: False)
    credentials.set_secret("GROQ_API_KEY", FAKE_KEY)
    line = credentials.describe("GROQ_API_KEY")
    assert FAKE_KEY not in line
    assert "••••1234" in line
    assert "••••" in line
    assert secret_guard.mask("short") == "••••"


def test_a_key_never_reaches_a_log_line(tmp_path):
    log_path = tmp_path / "nova.log"
    handler = logging.FileHandler(log_path, encoding="utf-8")
    logger = logging.getLogger("NOVA.test.secrets")
    logger.addHandler(handler)
    logger.propagate = False
    secret_guard.remember(FAKE_KEY)
    secret_guard.install_log_scrub()
    try:
        logger.error("request failed with key " + FAKE_KEY)
        logger.error("request failed with %s", FAKE_KEY)
        logger.warning("shaped key %s", SHAPED_KEY)
        try:
            raise RuntimeError("boom " + FAKE_KEY)
        except RuntimeError:
            logger.exception("unhandled")
    finally:
        handler.close()
        logger.handlers.clear()
    text = log_path.read_text(encoding="utf-8")
    assert FAKE_KEY not in text
    assert SHAPED_KEY not in text
    assert "[redacted-key]" in text


def test_a_key_never_reaches_the_audit_log(tmp_path):
    from app.core.audit_log import AuditLog

    secret_guard.remember(FAKE_KEY)
    audit = AuditLog(tmp_path)
    audit.record("connect", "groq?key=" + FAKE_KEY, detail="stored " + FAKE_KEY)
    for path in (audit.json_path, audit.text_path):
        text = path.read_text(encoding="utf-8")
        assert FAKE_KEY not in text
        assert "redacted" in text


def test_a_key_never_reaches_the_diagnostics_report(tmp_path):
    from app.core.diagnostics_report import DiagnosticsInput, write_report

    secret_guard.remember(FAKE_KEY)
    data = DiagnosticsInput(version="0.11.0", errors=["failed with " + FAKE_KEY],
                            extra={"probe": "header " + SHAPED_KEY})
    path = write_report(tmp_path / "report.md", data)
    text = path.read_text(encoding="utf-8")
    assert FAKE_KEY not in text
    assert SHAPED_KEY not in text


def test_a_key_pasted_into_the_chat_is_not_kept_on_screen():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from app.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    secret_guard.remember(FAKE_KEY)
    window = MainWindow()
    try:
        window._append_chat("Sir", "here is my key " + FAKE_KEY)
        app.processEvents()
        shown = window.chat_view.toPlainText()
        assert FAKE_KEY not in shown
        assert "[redacted-key]" in shown
    finally:
        window.close()
        app.processEvents()


def test_no_file_nova_writes_contains_the_key(fake_keyring, tmp_path, monkeypatch):
    """The end-to-end check: store a key, use it in every write path, then look."""
    from app.core.audit_log import AuditLog
    from app.core.diagnostics_report import DiagnosticsInput, write_report

    data_dir = tmp_path / "appdata"
    data_dir.mkdir()
    monkeypatch.setattr(credentials, "_dpapi_available", lambda: False)
    credentials.set_secret("GROQ_API_KEY", FAKE_KEY)

    audit = AuditLog(data_dir / "audit")
    audit.record("probe", FAKE_KEY, detail=FAKE_KEY)
    write_report(data_dir / "report.md", DiagnosticsInput(version="0.11.0",
                                                         errors=[FAKE_KEY]))
    log_path = data_dir / "nova.log"
    handler = logging.FileHandler(log_path, encoding="utf-8")
    logger = logging.getLogger("NOVA.test.scan")
    logger.addHandler(handler)
    logger.propagate = False
    secret_guard.install_log_scrub()
    logger.error("key %s", FAKE_KEY)
    handler.close()
    logger.handlers.clear()

    for path in data_dir.rglob("*"):
        if not path.is_file():
            continue
        blob = path.read_bytes()
        assert FAKE_KEY.encode() not in blob, "the key reached " + str(path)


def test_no_home_directory_is_not_a_crash(monkeypatch):
    """Windows raises when it cannot work out a home directory; a missing key
    must still be reported as missing, not as an exception."""
    from pathlib import Path

    monkeypatch.setattr(credentials, "_keyring", lambda: None)
    monkeypatch.setattr(credentials, "_dpapi_available", lambda: True)
    monkeypatch.setattr(credentials.os, "environ", {})
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: (_ for _ in ()).throw(
        RuntimeError("Could not determine home directory."))))
    assert credentials.get_secret("GEMINI_API_KEY") is None
    assert credentials.describe("GEMINI_API_KEY") in ("not set", "saved but unreadable here")


def test_a_key_that_was_never_saved_is_not_called_unreadable(monkeypatch, tmp_path):
    """No vault on this machine means "not set", not "saved but unreadable"."""
    monkeypatch.setattr(credentials, "_keyring", lambda: None)
    monkeypatch.setattr(credentials, "_dpapi_available", lambda: False)
    monkeypatch.setattr(credentials, "credentials_dir", lambda: tmp_path)
    assert credentials.get_secret("GROQ_API_KEY") is None
    assert credentials.describe("GROQ_API_KEY") == "not set"
    assert credentials.read_error("GROQ_API_KEY") == ""
