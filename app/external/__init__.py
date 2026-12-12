"""Driving the user's real applications, with the same floor as everything else.

What is in here:

  guard.py         classify, ask, record. The only path to a real action.
  driver.py        accessibility tree first, keyboard and clipboard second,
                   coordinates last. Honest refusal on a machine that cannot.
  apps.py          the applications NOVA may drive, with fixed launch commands.
  browser.py       Chrome and WhatsApp, including a send that always asks.
  coding_agent.py  the editor-and-terminal supervisor around the coding harness.
  brief.py         a plain-English brief turned into a real prompt for a target.
  multi_ai.py      the ChatGPT/Claude mechanism, off, with the reason next to it.
"""
from app.external.guard import (
    ApprovalDenied, Decision, ExternalAction, ExternalGuard,
)
from app.external.driver import (
    Element, ElementNotFound, PlatformUnsupported, UiDriver, UnsupportedDriver,
    WindowsUiDriver, select_driver,
)
from app.external.apps import PROFILES, AppProfile, profile_for
from app.external.browser import BrowserAgent, WhatsAppAgent
from app.external.coding_agent import ExternalCodingAgent, ExternalRun
from app.external.brief import Brief, build_prompt, handoff, parse_brief
from app.external.multi_ai import SETTING_KEY, WARNING, MultiAiCollaboration

__all__ = [
    "ApprovalDenied", "Decision", "ExternalAction", "ExternalGuard",
    "Element", "ElementNotFound", "PlatformUnsupported", "UiDriver",
    "UnsupportedDriver", "WindowsUiDriver", "select_driver",
    "PROFILES", "AppProfile", "profile_for",
    "BrowserAgent", "WhatsAppAgent",
    "ExternalCodingAgent", "ExternalRun",
    "Brief", "build_prompt", "handoff", "parse_brief",
    "SETTING_KEY", "WARNING", "MultiAiCollaboration",
]
