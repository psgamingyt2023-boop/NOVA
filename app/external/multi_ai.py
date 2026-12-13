"""Asking ChatGPT and Claude in the browser, and putting the answers together.

This exists because the user asked for it. It is off, it stays off until he turns
it on, and the switch says what it is:

  * it drives their web pages the way a browser automation would, which their
    terms do not allow, so an account can be limited or closed over it;
  * it breaks whenever they change their page, with no notice and no fix from us;
  * it produces worse code than asking the same models through an API, because
    the page has no idea what a file is.

Nothing here is tested against their live sites, and nothing here claims to work.
The mechanism is real: it opens the pages, types the request, reads what is on
screen through the accessibility tree, and assembles the replies. Whether that
still matches their page today is the user's risk, which is why it is opt-in.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

from app.external import apps
from app.external.driver import UiDriver
from app.external.guard import ExternalAction, ExternalGuard

SETTING_KEY = "external/multi_ai_collaboration"

WARNING = (
    "Asks ChatGPT and Claude through their web pages in Chrome. This breaks their "
    "terms of use (an account can be limited or closed), it stops working whenever "
    "they change their page, and the code it collects is worse than the same models "
    "give through an API. Off by default, untested against their live sites, and "
    "not a supported path. Every message it types is sent only after you approve it."
)

SITES = {
    "chatgpt": ("https://chatgpt.com/", "ChatGPT"),
    "claude": ("https://claude.ai/new", "Claude"),
}


@dataclass
class Collected:
    site: str
    text: str
    ok: bool = True
    note: str = ""


@dataclass
class Collaboration:
    request: str
    collected: list[Collected] = field(default_factory=list)

    def assembled(self) -> str:
        if not self.collected:
            return "Nothing was collected."
        parts = [f"## Request\n\n{self.request}\n"]
        for item in self.collected:
            heading = f"## {item.site}"
            if not item.ok:
                heading += " (failed)"
            body = item.text.strip() or item.note or "(nothing readable)"
            parts.append(f"{heading}\n\n{body}\n")
        usable = [item for item in self.collected if item.ok and item.text.strip()]
        if len(usable) > 1:
            parts.append(
                "## Next step\n\n"
                "Two answers are above. They were read off a page, so treat them as "
                "drafts: compare them yourself, take the parts that fit, and check "
                "anything you keep. NOVA does not merge code it could not verify.")
        return "\n".join(parts)


class MultiAiCollaboration:
    """The mechanism, gated behind an explicit opt-in that defaults to off."""

    def __init__(self, driver: UiDriver, guard: ExternalGuard,
                 enabled: bool = False, profile: apps.AppProfile = None) -> None:
        self.driver = driver
        self.guard = guard
        self.enabled = bool(enabled)
        self.profile = profile or apps.PROFILES["chrome"]

    # -- the switch --------------------------------------------------------
    @staticmethod
    def warning() -> str:
        return WARNING

    def status(self) -> dict:
        return {
            "enabled": self.enabled,
            "label": "Multi-AI collaboration (off by default, not supported)",
            "warning": WARNING,
            "setting": SETTING_KEY,
        }

    # -- the run -----------------------------------------------------------
    def run(self, request: str, sites: Sequence[str] = ("chatgpt", "claude")) -> Collaboration:
        text = str(request or "").strip()
        if not text:
            raise ValueError("There is nothing to ask.")
        if not self.enabled:
            raise PermissionError(
                "Multi-AI collaboration is off. Turn it on in settings first; it is "
                "off by default because it breaks the sites' terms and it breaks "
                "whenever their pages change.")
        result = Collaboration(request=text)
        for key in sites:
            url, label = SITES.get(str(key).casefold(), ("", ""))
            if not url:
                result.collected.append(Collected(site=str(key), text="", ok=False,
                                                  note="unknown site"))
                continue
            try:
                answer = self._ask(url, label, text)
            except Exception as error:                          # noqa: BLE001
                result.collected.append(Collected(site=label, text="", ok=False,
                                                  note=str(error)[:200]))
                continue
            result.collected.append(Collected(site=label, text=answer))
        return result

    def _ask(self, url: str, label: str, text: str) -> str:
        self.guard.run(
            ExternalAction(kind="open_url", target=url, app=self.profile.label),
            lambda: apps.launch(self.profile, [url]),
        )
        self.guard.run(
            ExternalAction(kind="focus_window", target=label, app=self.profile.label),
            lambda: self.driver.focus_window(label),
        )
        # Typing into their page and submitting is a send as the user, so it is a
        # confirm with the exact words, every time.
        self.guard.run(
            ExternalAction(kind="send_message", target=label, app=self.profile.label,
                           words=text, risk="sensitive",
                           detail="paste the request into the page and submit it"),
            lambda: self._type_and_submit(label, text),
        )
        return self.driver.read_window_text(label, 6000)

    def _type_and_submit(self, label: str, text: str) -> str:
        box = self.driver.find(name="Message", window=label)
        self.driver.set_value(box, text)
        self.driver.send_keys("enter")
        return f"Asked {label}."
