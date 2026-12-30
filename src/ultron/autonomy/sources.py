"""Web, mail and calendar: read only, each through its own gate.

AUTONOMY_FLOOR.md §1 allows reading these while he is away, §2 forbids acting on
them, and §4 forbids putting what they contain into any outbound request other
than the configured model provider.

Each source has its own rules, because the ways they go wrong differ:

* **Web** - the danger is the request itself. A URL may not carry credentials,
  may not point at this machine or the local network, and may not be fetched if
  the switch is off. What comes back is text, and it only leaves again through
  the egress gate.
* **Mail** - the danger is the mailbox. Reading is allowed; sending, deleting,
  archiving and replying are outward actions and go through the outward gate
  instead, never here.
* **Calendar** - the danger is accepting or declining on his behalf. Reading is
  allowed; every change is an outward action.

None of the three can write anything, anywhere.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

from ultron.autonomy.approvals import ApprovalStore
from ultron.autonomy.log import ActionLog, ActionLogError
from ultron.autonomy.settings import AutonomySettings

#: How much of a page or a message body is kept.
MAX_TEXT = 40_000
#: How many messages or events one read may return.
MAX_ITEMS = 50


class SourceRefused(ActionLogError):
    """This read may not happen, and the message says why."""


@dataclass
class SourceResult:
    ok: bool
    reason: str
    text: str = ""
    items: list[dict[str, Any]] | None = None


class SourceGate:
    """The door for web, mail and calendar reads."""

    def __init__(
        self,
        settings: AutonomySettings,
        *,
        log: ActionLog | None = None,
        approvals: ApprovalStore | None = None,
    ) -> None:
        self.settings = settings
        self.log = log or ActionLog(settings.base)
        self.approvals = approvals or ApprovalStore(settings.base)

    # ------------------------------------------------------------------ checks

    def _check_switch(self, what: str, target: str) -> None:
        if not self.settings.enabled:
            raise self._refuse(what, target, "the autonomy switch is off")

    def _check_approval(self, what: str, target: str, approval_id: str | None) -> None:
        """Ask-first needs a card for the exact thing, like every other read."""
        if self.settings.mode != "ask":
            return
        card = None
        if approval_id:
            try:
                card = self.approvals.get(approval_id)
            except ActionLogError:
                card = None
            if card and card.get("target") != target:
                card = None
        if card is None:
            card = self.approvals.allowed_for(what, target)
        if card is None:
            raise self._refuse(what, target, "this needs his approval on a card naming this exact address")
        self.approvals.consume(card["id"])

    def _refuse(self, what: str, target: str, reason: str) -> SourceRefused:
        try:
            self.log.record_external(
                "read", target or what, summary=f"refused: {reason}", why_not_undoable=reason, refused=True
            )
        except ActionLogError:
            pass
        return SourceRefused(reason)

    # -------------------------------------------------------------------- web

    def check_url(self, url: str) -> str:
        """The rules a web read has to pass before a request is made."""
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise SourceRefused("refused: only http and https addresses can be read")
        if parsed.username or parsed.password:
            raise SourceRefused("refused: that address carries a username or password in it")
        host = (parsed.hostname or "").strip()
        if not host:
            raise SourceRefused("refused: that address has no host")
        if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local") or host.endswith(".internal"):
            raise SourceRefused("refused: that address is on this machine or the local network")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and (address.is_private or address.is_loopback or address.is_link_local or address.is_reserved):
            raise SourceRefused("refused: that address is private, loopback or reserved")
        return host

    def read_url(self, url: str, *, approval_id: str | None = None) -> SourceResult:
        self._check_switch("read", url)
        host = self.check_url(url)
        self._check_approval("read", url, approval_id)
        try:
            response = httpx.get(url, timeout=httpx.Timeout(20, connect=5), follow_redirects=True)
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001 - a failed read is not a failed run
            self.log.record_external("read", url, summary=f"web read failed: {type(exc).__name__}", why_not_undoable="nothing was changed")
            return SourceResult(False, f"could not read it: {type(exc).__name__}")
        text = response.text[:MAX_TEXT]
        self.log.record_external(
            "read", url, summary=f"read {len(text)} characters from {host}", why_not_undoable="a read cannot be undone"
        )
        return SourceResult(True, f"read from {host}", text=text)

    # ------------------------------------------------------------------- mail

    def read_mail(self, fetch: Callable[[], list[dict[str, Any]]], *, approval_id: str | None = None) -> SourceResult:
        """Read messages through the caller's own fetcher. Never sends, never deletes."""
        self._check_switch("read", "mail:inbox")
        self._check_approval("read", "mail:inbox", approval_id)
        try:
            messages = fetch() or []
        except Exception as exc:  # noqa: BLE001
            return SourceResult(False, f"could not read the mailbox: {type(exc).__name__}")
        items = [dict(m) for m in messages[:MAX_ITEMS]]
        self.log.record_external(
            "read", "mail:inbox", summary=f"read {len(items)} messages", why_not_undoable="a read cannot be undone"
        )
        return SourceResult(True, f"read {len(items)} messages", items=items)

    # --------------------------------------------------------------- calendar

    def read_calendar(self, fetch: Callable[[], list[dict[str, Any]]], *, approval_id: str | None = None) -> SourceResult:
        """Read events. Accepting, declining and creating are outward actions, not this."""
        self._check_switch("read", "calendar:primary")
        self._check_approval("read", "calendar:primary", approval_id)
        try:
            events = fetch() or []
        except Exception as exc:  # noqa: BLE001
            return SourceResult(False, f"could not read the calendar: {type(exc).__name__}")
        items = [dict(e) for e in events[:MAX_ITEMS]]
        self.log.record_external(
            "read", "calendar:primary", summary=f"read {len(items)} events", why_not_undoable="a read cannot be undone"
        )
        return SourceResult(True, f"read {len(items)} events", items=items)
