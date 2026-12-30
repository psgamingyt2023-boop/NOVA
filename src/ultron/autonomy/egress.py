"""Nothing of his leaves except to the model provider he configured.

AUTONOMY_FLOOR.md §4: unattended work may not put the contents of a file, mail or
calendar entry into any outbound request, query string or third-party service.
The configured model provider receives the text it is asked to work on; nothing
else does.

This is the only way text from his files goes anywhere. There is one permitted
destination - the provider URL the app is configured with - and a request to any
other host is refused and logged as a breach. The gate also caps how much text
can leave in one call, and refuses outright when the text looks like a secret,
because a summary is not worth a key.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from ultron.autonomy.log import ActionLog, ActionLogError
from ultron.autonomy.settings import is_credential_path

#: How much of his text may leave in one request, in characters.
MAX_CHARS = 40_000

#: Text that should never be summarised by a remote model, even inside a named folder.
_SECRET_MARKERS = ("-----BEGIN", "PRIVATE KEY", "api_key=", "apikey=", "password=", "secret=")


class EgressRefused(ActionLogError):
    """This request would send something somewhere it may not go."""


@dataclass
class EgressResult:
    sent: bool
    reason: str
    text: str = ""


def configured_provider() -> tuple[str, str, str]:
    """(provider name, base url, api key) exactly as the app is configured."""
    provider = (os.environ.get("ULTRON_BRAIN_PROVIDER") or "").strip().lower()
    base = (os.environ.get("ULTRON_BRAIN_BASE") or "").strip()
    if not base:
        base = {
            "nvidia": "https://integrate.api.nvidia.com/v1",
            "openrouter": "https://openrouter.ai/api/v1",
            "groq": "https://api.groq.com/openai/v1",
            "openai": "https://api.openai.com/v1",
        }.get(provider, "")
    key = (os.environ.get("ULTRON_BRAIN_KEY") or os.environ.get("NVIDIA_API_KEY") or os.environ.get("NIM_API_KEY") or "").strip()
    return provider, base.rstrip("/"), key


class EgressGate:
    """The one door out, and the log of everything that went through it."""

    def __init__(self, provider: str = "", base_url: str = "", api_key: str = "", *, log: ActionLog | None = None) -> None:
        name, base, key = configured_provider()
        self.provider = provider or name
        self.base_url = (base_url or base).rstrip("/")
        self.api_key = api_key or key
        self.log = log or ActionLog()

    # ------------------------------------------------------------------ checks

    def _host(self, url: str) -> str:
        return urlparse(url).hostname or ""

    def check(self, url: str, text: str) -> str:
        """Refuse anything that is not the configured provider. Returns the reason it is allowed."""
        if not self.base_url:
            raise EgressRefused("no model provider is configured, so nothing may leave")
        allowed_host = self._host(self.base_url)
        target_host = self._host(url)
        if target_host != allowed_host:
            raise EgressRefused(
                f"refused: {target_host or 'that address'} is not the model provider you configured ({allowed_host})"
            )
        if len(text) > MAX_CHARS:
            raise EgressRefused(f"refused: {len(text)} characters is more than one request may carry ({MAX_CHARS})")
        lowered = text.lower()
        for marker in _SECRET_MARKERS:
            if marker.lower() in lowered:
                raise EgressRefused("refused: that text looks like a key or a password")
        return f"to the configured provider ({allowed_host})"

    # ------------------------------------------------------------------ sending

    def summarise(self, text: str, *, instruction: str = "Summarise the following in a few plain sentences.") -> EgressResult:
        """Send his text to the provider he chose, and nowhere else."""
        if not self.api_key:
            return EgressResult(False, "no provider key is set, so nothing was sent")
        url = f"{self.base_url}/chat/completions"
        try:
            reason = self.check(url, text)
        except EgressRefused as exc:
            self._breach(str(exc), url)
            return EgressResult(False, str(exc))

        body = {
            "model": (os.environ.get("ULTRON_BRAIN_MODEL") or "nvidia/nemotron-3.5-lightning-30b-a3b").strip(),
            "messages": [
                {"role": "system", "content": "You summarise notes for their owner. Be brief and plain."},
                {"role": "user", "content": f"{instruction}\n\n{text}"},
            ],
            "max_tokens": 400,
            "temperature": 0.2,
            # Ask for the answer, not the working: the brain does the same, and
            # without it a reasoning model puts everything in reasoning_content.
            "reasoning_effort": "none",
        }
        try:
            response = httpx.post(
                url,
                json=body,
                headers={"Authorization": f"Bearer {self.api_key}"},
                timeout=httpx.Timeout(60, connect=5),
            )
            response.raise_for_status()
            data = response.json()
        except Exception as exc:  # noqa: BLE001 - a failed summary is not a failed run
            self.log.record_external(
                "outward",
                url,
                summary=f"summary request failed: {type(exc).__name__}",
                why_not_undoable="a request that failed changed nothing",
            )
            return EgressResult(False, f"the provider did not answer: {type(exc).__name__}")

        # The answer, not the model's working: a reasoning model can answer with
        # content null and put everything in reasoning_content.
        from ultron.engine.nim import final_answer_from

        content = ""
        for choice in data.get("choices") or []:
            message = (choice or {}).get("message") or {}
            answer = (message.get("content") or "").strip()
            if not answer:
                reasoning = (message.get("reasoning_content") or "").strip()
                answer = final_answer_from(reasoning) if reasoning else ""
            if answer:
                content = answer
                break
        self.log.record_external(
            "outward",
            url,
            summary=f"sent {len(text)} characters for a summary, {reason}",
            why_not_undoable="a request that has left cannot be taken back",
        )
        return EgressResult(bool(content), "summarised by the configured provider" if content else "the provider returned nothing", content)

    def _breach(self, reason: str, url: str) -> None:
        try:
            self.log.record_external(
                "outward",
                url or "unknown",
                summary=f"breach: {reason}",
                why_not_undoable="a refused request never left",
                refused=True,
            )
        except ActionLogError:
            pass
