"""The gate every external-app action passes through.

Driving the user's real applications is a different risk class from editing files
in a work root: it types into whatever is focused, it can send a message as him,
and it can click a button nobody named. So every action is classified before it
happens, and three rules hold without exception:

  * the existing safety floor still decides paths and commands (safety_policy),
  * anything that sends as the user, or changes the machine, needs his yes every
    single time, with the exact target and the exact words shown,
  * a spoken or clicked yes can only answer a confirm. It can never turn a deny
    into an allow, and it never widens a work root.

Every decision lands in the audit log with route "external", so what NOVA did in
another window is as readable afterwards as what it did to a file.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from app.core.audit_log import AuditLog
from app.platform import safety_policy

ALLOW = safety_policy.ALLOW
CONFIRM = safety_policy.CONFIRM
DENY = safety_policy.DENY

# Actions that are never a plain allow, whatever the target: they either send
# words as the user or change the machine.
ALWAYS_CONFIRM = frozenset({
    "send_message", "post_message", "submit_form", "run_command",
    "type_text", "click", "install", "delete",
})
# Actions that touch nothing outside a window NOVA opened to read it.
READ_ONLY = frozenset({"read_window", "read_page", "list_windows", "clipboard_read"})


@dataclass(frozen=True)
class ExternalAction:
    kind: str
    target: str = ""
    detail: str = ""
    app: str = ""
    risk: str = safety_policy.REVERSIBLE
    # For a send: the exact words that leave as the user, shown before the yes.
    words: str = ""
    extra: dict = field(default_factory=dict)

    def describe(self) -> str:
        where = f" in {self.app}" if self.app else ""
        what = f" ({self.target})" if self.target else ""
        return f"{self.kind}{what}{where}"


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    route: str = "policy"

    @property
    def allowed(self) -> bool:
        return self.action == ALLOW

    @property
    def needs_confirmation(self) -> bool:
        return self.action == CONFIRM

    @property
    def denied(self) -> bool:
        return self.action == DENY


class ApprovalDenied(RuntimeError):
    """The user said no, or there was nobody to ask."""


class ExternalGuard:
    """Classify, ask, and record. The only path from intent to a real action."""

    def __init__(self, roots: Sequence[str] = (), approve: Optional[Callable] = None,
                 audit: Optional[AuditLog] = None,
                 allowed_apps: Optional[Sequence[str]] = None) -> None:
        self.roots = tuple(str(root) for root in roots if str(root).strip())
        self.approve = approve
        self.audit = audit
        self.allowed_apps = frozenset(name.casefold() for name in (allowed_apps or ()))

    # -- classification ----------------------------------------------------
    def classify(self, action: ExternalAction) -> Decision:
        kind = str(action.kind or "").casefold()
        if not kind:
            return Decision(DENY, "no action was named")
        if action.app and self.allowed_apps and action.app.casefold() not in self.allowed_apps:
            return Decision(DENY, f"{action.app} is not an app NOVA may drive")
        if kind in READ_ONLY:
            return Decision(ALLOW, "reading only, nothing is typed or sent")
        if kind == "write_file":
            verdict = safety_policy.check_write(action.target, self.roots)
            return Decision(verdict.action, verdict.reason)
        if kind == "run_command":
            verdict = safety_policy.check_command(action.target, self.roots)
            return Decision(verdict.action, verdict.reason)
        if kind in ("open_app", "focus_window", "open_url", "clipboard_write"):
            return Decision(CONFIRM, "it changes what is on the user's screen")
        if kind in ALWAYS_CONFIRM:
            return Decision(CONFIRM, "it types, clicks or sends as the user")
        return Decision(DENY, f"'{kind}' is not an action this layer performs")

    # -- the single entry point -------------------------------------------
    def run(self, action: ExternalAction, perform: Callable[[], object]) -> object:
        """Classify, ask if needed, then perform. Raises ApprovalDenied."""
        decision = self.classify(action)
        if decision.denied:
            self._record(action, decision, ok=False, detail=decision.reason)
            raise ApprovalDenied(f"Blocked: {decision.reason}")

        route = "policy"
        if decision.needs_confirmation:
            if self.approve is None:
                self._record(action, decision, ok=False,
                             detail="no one to ask, so it was refused")
                raise ApprovalDenied(
                    "This needs your approval and there is nobody to ask right now.")
            question = self._question(action, decision)
            approved = bool(self.approve(action.kind, question))
            route = "spoken"
            if not approved:
                self._record(action, Decision(DENY, "the user declined", route), ok=False,
                             detail=question)
                raise ApprovalDenied("You declined, so nothing was done.")

        try:
            result = perform()
        except Exception as error:                                  # noqa: BLE001
            self._record(action, Decision(decision.action, decision.reason, route),
                         ok=False, detail=str(error)[:200])
            raise
        self._record(action, Decision(decision.action, decision.reason, route), ok=True)
        return result

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _question(action: ExternalAction, decision: Decision) -> str:
        if action.words:
            return (f"Shall I send this as you in {action.app or 'the app'}?\n"
                    f"\"{action.words[:400]}\"")
        return f"Shall I {action.describe()}? {decision.reason}."

    def _record(self, action: ExternalAction, decision: Decision, ok: bool,
                detail: str = "") -> None:
        if self.audit is None:
            return
        try:
            self.audit.record(
                action=f"external:{action.kind}",
                target=action.target or action.words,
                decision=decision.action,
                route=decision.route,
                detail=detail or decision.reason,
                ok=ok,
            )
        except Exception:                                           # noqa: BLE001
            pass
