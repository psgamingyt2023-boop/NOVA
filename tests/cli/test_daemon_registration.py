"""The server registration guard: a dead PID must never stop NOVA from starting.

NOVA: on 27 Dec 2026 his NOVA refused to start with

    RuntimeError: Another server is already registered (PID 1648)

while no NOVA was running. A server killed with taskkill never ran its cleanup, the
record kept a PID, and Windows handed that number to the next process to start. The
guard saw a live process and refused. These tests hold the two halves of the fix: a
record only counts when it names a NOVA server, and a record that names anything else
is cleared and the new registration goes through.
"""

from __future__ import annotations

import os

from ultron.cli import daemon_cmd


def test_a_live_process_that_is_not_ours_does_not_count(monkeypatch):
    # Windows is where PIDs are recycled onto strangers; Linux compares /proc identity.
    monkeypatch.setattr(daemon_cmd.sys, "platform", "win32")
    monkeypatch.setattr(daemon_cmd, "_pid_alive", lambda pid: True)
    monkeypatch.setattr(daemon_cmd, "_looks_like_our_server", lambda pid: False)
    assert daemon_cmd._registered_pid_alive(4321) is False


def test_a_dead_pid_does_not_count(monkeypatch):
    monkeypatch.setattr(daemon_cmd.sys, "platform", "win32")
    monkeypatch.setattr(daemon_cmd, "_pid_alive", lambda pid: False)
    assert daemon_cmd._registered_pid_alive(4321) is False


def test_a_live_nova_server_counts(monkeypatch):
    monkeypatch.setattr(daemon_cmd, "_pid_alive", lambda pid: True)
    monkeypatch.setattr(daemon_cmd, "_looks_like_our_server", lambda pid: True)
    monkeypatch.setattr(daemon_cmd.sys, "platform", "win32")
    assert daemon_cmd._registered_pid_alive(4321) is True


def test_a_stale_record_is_cleared_and_the_new_one_written(tmp_path, monkeypatch):
    pid_file = tmp_path / "server.pid"
    state_file = tmp_path / "server.json"
    pid_file.write_text("1648", encoding="utf-8")  # the number that blocked him
    monkeypatch.setattr(daemon_cmd, "_PID_FILE", pid_file)
    monkeypatch.setattr(daemon_cmd, "_STATE_FILE", state_file)
    monkeypatch.setattr(daemon_cmd, "_registered_pid_alive", lambda pid: False)
    monkeypatch.setattr(daemon_cmd, "_linux_process_identity", lambda pid: None)

    daemon_cmd._write_pid_unlocked(os.getpid(), "127.0.0.1", 8123)

    assert pid_file.read_text(encoding="utf-8").strip() == str(os.getpid())


def test_a_second_real_server_is_refused_in_words(tmp_path, monkeypatch):
    pid_file = tmp_path / "server.pid"
    pid_file.write_text("1648", encoding="utf-8")
    monkeypatch.setattr(daemon_cmd, "_PID_FILE", pid_file)
    monkeypatch.setattr(daemon_cmd, "_STATE_FILE", tmp_path / "server.json")
    monkeypatch.setattr(daemon_cmd, "_registered_pid_alive", lambda pid: True)

    try:
        daemon_cmd._write_pid_unlocked(os.getpid() + 1, "127.0.0.1", 8123)
    except RuntimeError as exc:
        message = str(exc)
        assert "already running" in message
        assert "tray" in message  # it says what he can do about it
    else:  # pragma: no cover - the guard must not vanish
        raise AssertionError("a second live NOVA server must be refused")
