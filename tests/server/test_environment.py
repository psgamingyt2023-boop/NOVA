"""The environment panel's facts: what the backend knows about itself."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron import diagnostics
from ultron.server.environment_routes import create_environment_router


@pytest.fixture()
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    return tmp_path


def client() -> TestClient:
    app = FastAPI()
    app.include_router(create_environment_router())
    return TestClient(app)


def test_it_reports_the_port_it_answered_on(home: Path) -> None:
    body = client().get("/v1/environment").json()

    assert body["answering"] is True
    assert body["product"] == "NOVA"
    assert isinstance(body["port"], int)
    assert body["port"] > 0  # the scope's own port, not a constant
    assert body["pid"] == os.getpid()
    assert body["log_dir"] == str(home)


def test_the_last_error_line_is_the_newest_one_written(home: Path) -> None:
    (home / "server-crash.log").write_text(
        "starting\nTraceback (most recent call last):\n  File \"x.py\"\nOSError: [WinError 10048] port in use\n",
        encoding="utf-8",
    )
    body = client().get("/v1/environment").json()

    assert body["last_error"]["file"] == "server-crash.log"
    assert "port in use" in body["last_error"]["line"]


def test_a_newer_log_wins_over_an_older_one(home: Path) -> None:
    older = home / "server-crash.log"
    older.write_text("Error: the first failure\n", encoding="utf-8")
    newer = home / "desktop-services.log"
    newer.write_text("Error: the second failure\n", encoding="utf-8")
    os.utime(older, (1_700_000_000, 1_700_000_000))
    os.utime(newer, (1_800_000_000, 1_800_000_000))

    assert diagnostics.last_error(home)["line"] == "Error: the second failure"


def test_no_logs_means_no_error_line_rather_than_an_invented_one(home: Path) -> None:
    body = client().get("/v1/environment").json()

    assert body["last_error"] is None
    assert body["log_files"] == []


def test_a_log_with_no_error_line_reports_nothing(home: Path) -> None:
    (home / "desktop.log").write_text("started\nlistening\nreplied\n", encoding="utf-8")

    assert client().get("/v1/environment").json()["last_error"] is None


def test_it_lists_the_log_files_that_exist(home: Path) -> None:
    (home / "server-crash.log").write_text("ok\n", encoding="utf-8")
    (home / "desktop.log").write_text("ok\n", encoding="utf-8")

    names = [f["name"] for f in client().get("/v1/environment").json()["log_files"]]

    assert names == ["server-crash.log", "desktop.log"]
