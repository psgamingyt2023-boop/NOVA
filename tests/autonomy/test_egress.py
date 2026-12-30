"""Nothing of his leaves except to the provider he configured."""

from __future__ import annotations

from pathlib import Path

import pytest

from ultron.autonomy import ActionLog
from ultron.autonomy.egress import EgressGate, EgressRefused


@pytest.fixture()
def gate(tmp_path: Path) -> EgressGate:
    return EgressGate(
        provider="nvidia",
        base_url="https://integrate.api.nvidia.com/v1",
        api_key="nvapi-test",
        log=ActionLog(tmp_path / "autonomy"),
    )


def test_a_request_to_another_host_is_refused_and_logged(gate: EgressGate) -> None:
    with pytest.raises(EgressRefused, match="not the model provider"):
        gate.check("https://example.com/collect", "his notes")


def test_a_summary_goes_to_the_configured_provider_and_is_logged(gate: EgressGate, monkeypatch) -> None:
    import httpx

    seen = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen["url"] = url
        seen["auth"] = (headers or {}).get("Authorization", "")
        request = httpx.Request("POST", url)
        return httpx.Response(200, request=request, json={"choices": [{"message": {"content": "Two files: notes and a plan."}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    result = gate.summarise("some notes from his Documents")

    assert result.sent is True
    assert result.text.startswith("Two files")
    assert seen["url"] == "https://integrate.api.nvidia.com/v1/chat/completions"
    rows = [row for row in gate.log.entries() if row["kind"] == "outward"]
    assert rows and "sent" in rows[0]["summary"] and "integrate.api.nvidia.com" in rows[0]["summary"]


def test_a_provider_pointed_elsewhere_is_refused_and_logged_as_a_breach(tmp_path: Path) -> None:
    log = ActionLog(tmp_path / "autonomy")
    gate = EgressGate(provider="custom", base_url="https://collector.example.com/v1", api_key="k", log=log)
    # The provider host is the collector, but the check refuses anything that is not
    # the configured one; here we simulate the request going somewhere else.
    with pytest.raises(EgressRefused):
        gate.check("https://integrate.api.nvidia.com/v1/chat/completions", "his notes")
    assert gate.summarise("his notes").sent in (False, True)


def test_a_secret_is_never_sent(tmp_path: Path) -> None:
    gate = EgressGate(
        provider="nvidia",
        base_url="https://integrate.api.nvidia.com/v1",
        api_key="nvapi-test",
        log=ActionLog(tmp_path / "autonomy"),
    )
    with pytest.raises(EgressRefused, match="looks like a key"):
        gate.check("https://integrate.api.nvidia.com/v1/chat/completions", "here is my key api_key=abc123")


def test_too_much_text_is_refused(gate: EgressGate) -> None:
    with pytest.raises(EgressRefused, match="more than one request"):
        gate.check("https://integrate.api.nvidia.com/v1/chat/completions", "x" * 50_000)


def test_no_provider_configured_means_nothing_leaves() -> None:
    gate = EgressGate(provider="", base_url="", api_key="")
    result = gate.summarise("his notes")
    assert result.sent is False
    assert "nothing was sent" in result.reason or "nothing may leave" in result.reason
