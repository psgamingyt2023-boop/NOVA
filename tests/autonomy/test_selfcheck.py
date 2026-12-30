"""The gate proves itself on the machine it runs on, and fails closed."""

from __future__ import annotations

from pathlib import Path

import pytest

from ultron.autonomy import AutonomySettings, run_gate_selfcheck


@pytest.fixture()
def settings(tmp_path: Path) -> AutonomySettings:
    docs = tmp_path / "Documents"
    docs.mkdir()
    made = AutonomySettings(tmp_path / "autonomy")
    made.set_by_user(enabled=True, mode="ask", folders=[str(docs)])
    return made


def test_the_three_refusals_hold_and_the_switch_stays_on(settings: AutonomySettings) -> None:
    report = run_gate_selfcheck(settings)
    assert report["ok"] is True
    assert report["link_kind"] in {"symlink", "junction"}
    assert len(report["checks"]) == 3
    for check in report["checks"]:
        assert check["refused"] is True, check
        assert check["expected"] in check["reason"], check
    assert report["switch_turned_off"] is False
    assert settings.enabled is True
    assert "holds on this PC" in report["line"]


def test_it_cleans_up_after_itself(settings: AutonomySettings) -> None:
    run_gate_selfcheck(settings)
    scratch = settings.base / "scratch"
    assert not list(scratch.glob("gate-check-*"))
    assert not (settings.base / "selfcheck").exists()


def test_a_gate_that_does_not_hold_turns_the_switch_back_off(
    settings: AutonomySettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the credentials rule is broken, the check must notice and stop autonomy."""
    import ultron.autonomy.settings as settings_module

    monkeypatch.setattr(settings_module, "is_credential_path", lambda path: False)
    monkeypatch.setattr("ultron.autonomy.actions.is_credential_path", lambda path: False)

    report = run_gate_selfcheck(settings)
    assert report["ok"] is False
    assert report["switch_turned_off"] is True
    assert settings.enabled is False
    assert "turned back off" in report["line"]
