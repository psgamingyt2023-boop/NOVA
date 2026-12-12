"""Chrome and WhatsApp, driven the way a person drives them.

Same control hierarchy as everywhere else: the accessibility tree first, keys and
clipboard second, coordinates last (and only through the driver, which records
that it fell back).

Two rules are enforced here rather than trusted to a prompt:

  * reading a page is an allow, because it types nothing and sends nothing;
  * sending words as the user is a confirm, every single time, with the exact
    text shown before the yes. There is no path in this module that posts in the
    background, and no setting that turns one on.
"""
from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from typing import Optional

from app.external import apps
from app.external.driver import ElementNotFound, UiDriver
from app.external.guard import ExternalAction, ExternalGuard

SEARCH_ENGINES = {
    "google": "https://www.google.com/search?q=",
    "duckduckgo": "https://duckduckgo.com/?q=",
    "bing": "https://www.bing.com/search?q=",
}


def search_url(query: str, engine: str = "google") -> str:
    base = SEARCH_ENGINES.get(str(engine or "google").casefold())
    if not base:
        raise ValueError("Unknown search engine: " + str(engine))
    return base + urllib.parse.quote_plus(str(query or "").strip())


@dataclass
class PageRead:
    url: str
    text: str
    tier: str


class BrowserAgent:
    """Chrome: open, search, read, fill, click. Never injects scripts."""

    def __init__(self, driver: UiDriver, guard: ExternalGuard,
                 profile: apps.AppProfile = None) -> None:
        self.driver = driver
        self.guard = guard
        self.profile = profile or apps.PROFILES["chrome"]

    def _window(self) -> str:
        return self.profile.window_hints[0]

    def open_url(self, url: str) -> str:
        target = str(url or "").strip()
        if not target.startswith(("http://", "https://")):
            raise ValueError("Only http and https addresses can be opened.")
        return str(self.guard.run(
            ExternalAction(kind="open_url", target=target, app=self.profile.label),
            lambda: apps.launch(self.profile, [target]),
        ))

    def search(self, query: str, engine: str = "google") -> str:
        return self.open_url(search_url(query, engine))

    def read_page(self, limit: int = 4000) -> PageRead:
        text = self.guard.run(
            ExternalAction(kind="read_page", app=self.profile.label,
                           target=self._window()),
            lambda: self.driver.read_window_text(self._window(), limit),
        )
        return PageRead(url=self._window(), text=str(text), tier=self.driver.last_tier)

    def fill_field(self, label: str, text: str) -> str:
        def perform() -> str:
            element = self.driver.find(name=label, window=self._window())
            return self.driver.set_value(element, text)

        return str(self.guard.run(
            ExternalAction(kind="type_text", target=label, app=self.profile.label,
                           detail="fill a field on the page"),
            perform,
        ))

    def click(self, name: str) -> str:
        def perform() -> str:
            element = self.driver.find(name=name, window=self._window())
            return self.driver.invoke(element)

        return str(self.guard.run(
            ExternalAction(kind="click", target=name, app=self.profile.label),
            perform,
        ))


class WhatsAppAgent:
    """WhatsApp: open a chat, compose, and send only after an explicit yes."""

    def __init__(self, driver: UiDriver, guard: ExternalGuard,
                 profile: apps.AppProfile = None) -> None:
        self.driver = driver
        self.guard = guard
        self.profile = profile or apps.PROFILES["whatsapp"]

    def open(self) -> str:
        return str(self.guard.run(
            ExternalAction(kind="open_app", target=self.profile.label),
            lambda: apps.launch(self.profile),
        ))

    def open_chat(self, contact: str) -> str:
        def perform() -> str:
            self.driver.focus_window(self.profile.window_hints[0])
            box = self.driver.find(name="Search", window=self.profile.window_hints[0])
            self.driver.set_value(box, contact)
            self.driver.send_keys("enter")
            return f"Opened the chat with {contact}."

        return str(self.guard.run(
            ExternalAction(kind="type_text", target=contact, app=self.profile.label,
                           detail="search for the chat"),
            perform,
        ))

    def compose(self, contact: str, text: str) -> str:
        """Type the message into the box. Nothing is sent by this call."""
        def perform() -> str:
            box = self.driver.find(name="Type a message", window=self.profile.window_hints[0])
            self.driver.set_value(box, text)
            return f"Typed the message to {contact}. It has not been sent."

        return str(self.guard.run(
            ExternalAction(kind="type_text", target=contact, app=self.profile.label,
                           words=text, detail="type into the message box"),
            perform,
        ))

    def send(self, contact: str, text: str) -> str:
        """Send as the user. Always a confirm, always with the words shown."""
        def perform() -> str:
            box = self.driver.find(name="Type a message", window=self.profile.window_hints[0])
            self.driver.set_value(box, text)
            self.driver.send_keys("enter")
            return f"Sent to {contact}."

        return str(self.guard.run(
            ExternalAction(kind="send_message", target=contact, app=self.profile.label,
                           words=text, risk="sensitive"),
            perform,
        ))
