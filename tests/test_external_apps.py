"""The external-apps layer: the floor holds, and nothing pretends to work.

Everything here runs without Windows, without a real browser and without a real
editor. That is the point: the decisions are pure, the driver is injected, and a
machine that cannot do the work says so instead of half-doing it.
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest

from app.core.audit_log import AuditLog
from app.external import apps, brief, browser, coding_agent, guard, multi_ai
from app.external.driver import (
    Element, ElementNotFound, PlatformUnsupported, UnsupportedDriver, select_driver,
)


class FakeDriver:
    """Records what it was asked to do, and answers like a cooperative app."""

    def __init__(self, windows=("Google Chrome", "WhatsApp"), text="a page",
                 elements=None):
        self.windows = list(windows)
        self.text = text
        self.elements = elements or {}
        self.calls = []
        self.last_tier = "accessibility"
        self.tier = "accessibility"

    def available(self):
        return True

    def why_unavailable(self):
        return "Fake driver."

    def tree_available(self):
        return True

    def list_windows(self):
        self.calls.append(("list_windows",))
        return list(self.windows)

    def find(self, name="", control_type="", window=""):
        self.calls.append(("find", name, window))
        if name in self.elements:
            return self.elements[name]
        return Element(name=name or "element", control_type="Edit", window=window)

    def read_window_text(self, window="", limit=4000):
        self.calls.append(("read_window_text", window, limit))
        return self.text[:limit]

    def focus_window(self, window):
        self.calls.append(("focus_window", window))
        return f"Focused {window}."

    def invoke(self, element):
        self.calls.append(("invoke", element.name))
        return f"Invoked {element.name}."

    def set_value(self, element, text):
        self.calls.append(("set_value", element.name, text))
        return f"Set {element.name}."

    def type_text(self, text):
        self.calls.append(("type_text", text))
        return "typed"

    def send_keys(self, spec):
        self.calls.append(("send_keys", spec))
        return f"Sent {spec}."

    def clipboard_write(self, text):
        self.calls.append(("clipboard_write", text))
        return "copied"

    def clipboard_read(self):
        return "clipboard"

    def click(self, x, y, double=False):
        self.calls.append(("click", x, y, double))
        self.last_tier = "coordinates"
        return "clicked"


@pytest.fixture()
def audit(tmp_path):
    return AuditLog(tmp_path / "audit")


# ------------------------------------------------------------------- guard
def test_a_read_is_allowed_and_a_write_outside_the_root_is_denied(tmp_path, audit):
    inside = tmp_path / "project"
    inside.mkdir()
    gateway = guard.ExternalGuard(roots=[str(inside)], approve=lambda *_: True, audit=audit)

    allowed = gateway.classify(guard.ExternalAction(kind="read_page", target="Chrome"))
    assert allowed.allowed

    outside = gateway.classify(guard.ExternalAction(
        kind="write_file", target=str(tmp_path / "elsewhere.py")))
    assert outside.denied
    assert "outside every declared work root" in outside.reason

    system = gateway.classify(guard.ExternalAction(
        kind="write_file", target=r"C:\Windows\System32\drivers\etc\hosts"))
    assert system.denied


def test_a_destructive_command_is_denied_before_any_approval_is_asked(tmp_path, audit):
    asked = []
    gateway = guard.ExternalGuard(roots=[str(tmp_path)],
                                 approve=lambda kind, q: asked.append(q) or True,
                                 audit=audit)
    with pytest.raises(guard.ApprovalDenied):
        gateway.run(guard.ExternalAction(kind="run_command", target="format c:"),
                    lambda: pytest.fail("a denied command must never run"))
    assert asked == []          # the floor decided, the user was not bothered


def test_a_command_needs_a_yes_and_a_no_stops_it(tmp_path, audit):
    # Not a recognised read-only project command, so it is a confirm, not an allow.
    action = guard.ExternalAction(kind="run_command", target="my-project-script --build")
    gateway = guard.ExternalGuard(roots=[str(tmp_path)], approve=lambda k, q: True,
                                 audit=audit)
    assert gateway.classify(action).needs_confirmation

    declining = guard.ExternalGuard(roots=[str(tmp_path)], approve=lambda k, q: False,
                                   audit=audit)
    with pytest.raises(guard.ApprovalDenied):
        declining.run(action, lambda: pytest.fail("must not run after a no"))


def test_nothing_happens_when_there_is_no_one_to_ask(tmp_path, audit):
    gateway = guard.ExternalGuard(roots=[str(tmp_path)], approve=None, audit=audit)
    with pytest.raises(guard.ApprovalDenied):
        gateway.run(guard.ExternalAction(kind="type_text", target="a field"),
                    lambda: pytest.fail("must not type without an approver"))


def test_a_send_shows_the_exact_words_and_an_unknown_app_is_refused(tmp_path, audit):
    seen = []
    gateway = guard.ExternalGuard(roots=[str(tmp_path)],
                                 approve=lambda kind, q: seen.append(q) or True,
                                 audit=audit,
                                 allowed_apps=["whatsapp", "google chrome"])
    gateway.run(guard.ExternalAction(kind="send_message", app="whatsapp",
                                     target="Amit", words="meeting at 4"),
                lambda: "sent")
    assert "meeting at 4" in seen[0]
    assert "send this as you" in seen[0]

    other = gateway.classify(guard.ExternalAction(kind="type_text", app="notepad"))
    assert other.denied
    assert "not an app NOVA may drive" in other.reason


def test_unknown_action_kinds_are_refused_rather_than_guessed(tmp_path, audit):
    gateway = guard.ExternalGuard(roots=[str(tmp_path)], approve=lambda *_: True,
                                 audit=audit)
    assert gateway.classify(guard.ExternalAction(kind="rm_rf")).denied
    assert gateway.classify(guard.ExternalAction(kind="")).denied


def test_every_decision_lands_in_the_audit_log(tmp_path, audit):
    gateway = guard.ExternalGuard(roots=[str(tmp_path)], approve=lambda *_: True, audit=audit)
    gateway.run(guard.ExternalAction(kind="open_url", target="https://example.com"),
                lambda: "opened")
    lines = audit.tail(10)
    assert any("external:open_url" in line for line in lines)
    assert any("example.com" in line for line in lines)


# ------------------------------------------------------------------ driver
def test_a_non_windows_machine_refuses_instead_of_half_driving():
    driver = UnsupportedDriver()
    assert driver.available() is False
    assert "Windows" in driver.why_unavailable()
    with pytest.raises(PlatformUnsupported):
        driver.list_windows()
    with pytest.raises(PlatformUnsupported):
        driver.type_text("hello")


def test_select_driver_is_honest_about_the_platform():
    driver = select_driver()
    if os.name == "nt":
        assert driver.available() is True
    else:
        assert isinstance(driver, UnsupportedDriver)
        assert driver.available() is False


def test_app_profiles_are_fixed_commands_and_unknown_apps_are_refused():
    assert apps.profile_for("vscode").label == "VS Code"
    with pytest.raises(ValueError):
        apps.profile_for("definitely-not-an-app")
    # The argv comes from the profile, never from text a model wrote.
    absent = apps.AppProfile(key="absent", label="Absent App", kind=apps.EDITOR,
                             exe_names=("definitely-absent-binary.exe",),
                             window_hints=())
    with pytest.raises(FileNotFoundError):
        apps.launch_argv(absent, ["--goto", "a.py:1"])
    assert apps.is_installed(absent) is False


# ---------------------------------------------------------------- browsers
def test_chrome_search_builds_a_real_url_and_reading_is_free(tmp_path, audit):
    driver = FakeDriver(text="Search results: python testing")
    gateway = guard.ExternalGuard(roots=[str(tmp_path)], approve=lambda *_: True, audit=audit)
    page = browser.BrowserAgent(driver, gateway)

    assert browser.search_url("python unit test", "duckduckgo").startswith(
        "https://duckduckgo.com/?q=python+unit+test")
    read = page.read_page()
    assert "python testing" in read.text
    assert read.tier == "accessibility"


def test_opening_a_url_asks_first(tmp_path, audit, monkeypatch):
    driver = FakeDriver()
    asked = []
    gateway = guard.ExternalGuard(roots=[str(tmp_path)],
                                 approve=lambda k, q: asked.append(q) or True, audit=audit)
    monkeypatch.setattr(apps, "launch", lambda profile, extra=(), cwd=None: 4242)
    page = browser.BrowserAgent(driver, gateway)
    page.open_url("https://example.com")
    assert asked and "changes what is on the user's screen" in asked[0]
    with pytest.raises(ValueError):
        page.open_url("file:///C:/Windows/System32")


def test_whatsapp_send_needs_a_yes_with_the_words_shown(tmp_path, audit):
    driver = FakeDriver(windows=("WhatsApp",))
    asked = []
    gateway = guard.ExternalGuard(roots=[str(tmp_path)],
                                 approve=lambda k, q: asked.append(q) or True, audit=audit)
    agent = browser.WhatsAppAgent(driver, gateway)
    agent.send("Amit", "running late, 10 minutes")
    assert "running late, 10 minutes" in asked[0]
    assert ("send_keys", "enter") in driver.calls


def test_whatsapp_send_does_nothing_at_all_without_approval(tmp_path, audit):
    driver = FakeDriver(windows=("WhatsApp",))
    gateway = guard.ExternalGuard(roots=[str(tmp_path)], approve=lambda k, q: False,
                                 audit=audit)
    agent = browser.WhatsAppAgent(driver, gateway)
    with pytest.raises(guard.ApprovalDenied):
        agent.send("Amit", "hello")
    assert not any(call[0] == "send_keys" for call in driver.calls)


def test_composing_is_not_sending(tmp_path, audit):
    driver = FakeDriver(windows=("WhatsApp",))
    gateway = guard.ExternalGuard(roots=[str(tmp_path)], approve=lambda *_: True, audit=audit)
    agent = browser.WhatsAppAgent(driver, gateway)
    agent.compose("Amit", "draft only")
    assert not any(call[0] == "send_keys" for call in driver.calls)
    assert ("set_value", "Type a message", "draft only") in driver.calls


# ------------------------------------------------------------------- brief
def test_a_brief_becomes_four_different_documents():
    text = ("Build a timetable web app for students. It must not need a server. "
            "The tests should pass for adding a subject. Not needed: login.")
    parsed = brief.parse_brief(text, project="timetable", stack="HTML and JS")
    assert parsed.goal.startswith("Build a timetable web app")
    assert parsed.constraints and parsed.acceptance and parsed.out_of_scope

    chat = brief.build_prompt(parsed, "chat_model")
    coding = brief.build_prompt(parsed, "coding_tool")
    freelancer = brief.build_prompt(parsed, "freelancer")
    issue = brief.build_prompt(parsed, "repo_issue")

    assert "WHAT I WANT BACK" in chat and "RULES" in chat
    assert "Acceptance" in coding and "How to work" in coding
    assert "BEFORE YOU QUOTE" in freelancer and "DELIVERABLES" in freelancer
    assert "Steps to reproduce" in issue and "Acceptance criteria" in issue
    assert len({chat, coding, freelancer, issue}) == 4
    for document in (chat, coding, freelancer, issue):
        assert "timetable" in document


def test_an_unknown_target_is_refused():
    parsed = brief.parse_brief("do a thing")
    with pytest.raises(ValueError):
        brief.build_prompt(parsed, "my-friend")


def test_handoff_copies_and_never_sends(tmp_path, audit):
    driver = FakeDriver()
    message = brief.handoff("the prompt", "clipboard", driver=driver)
    assert ("clipboard_write", "the prompt") in driver.calls
    assert "has not sent it anywhere" in message
    with pytest.raises(ValueError):
        brief.handoff("the prompt", "carrier-pigeon", driver=driver)


# ---------------------------------------------------------------- multi-ai
def test_multi_ai_is_off_by_default_and_says_why():
    driver = FakeDriver()
    gateway = guard.ExternalGuard(roots=[], approve=lambda *_: True)
    collaboration = multi_ai.MultiAiCollaboration(driver, gateway)
    assert collaboration.status()["enabled"] is False
    with pytest.raises(PermissionError) as error:
        collaboration.run("add dark mode")
    assert "off by default" in str(error.value)
    assert not driver.calls
    warning = multi_ai.MultiAiCollaboration.warning()
    assert "terms" in warning and "untested" in warning


def test_when_enabled_it_asks_both_sites_and_assembles_what_it_read(tmp_path, audit, monkeypatch):
    monkeypatch.setattr(apps, "launch", lambda profile, extra=(), cwd=None: 4242)
    driver = FakeDriver(windows=("ChatGPT", "Claude"), text="a candidate answer")
    asked = []
    gateway = guard.ExternalGuard(roots=[str(tmp_path)],
                                 approve=lambda k, q: asked.append(q) or True, audit=audit)
    collaboration = multi_ai.MultiAiCollaboration(driver, gateway, enabled=True)
    result = collaboration.run("add a dark mode toggle")
    assembled = result.assembled()
    assert "ChatGPT" in assembled and "Claude" in assembled
    assert "a candidate answer" in assembled
    assert any("add a dark mode toggle" in question for question in asked)
    assert "NOVA does not merge code it could not verify" in assembled


# ------------------------------------------------------------ coding agent
class FakeHarness:
    def __init__(self):
        self.on_event = None
        self.stop_calls = 0


class FakeCoder:
    def __init__(self, changes=("app/main.py",), status="ok"):
        self.harness = FakeHarness()
        self._changes = [type("Change", (), {"path": path})() for path in changes]
        self._status = status

    def run(self, task):
        if self.harness.on_event:
            for path in [c.path for c in self._changes]:
                self.harness.on_event({"stage": "edit", "path": path})
        return type("Result", (), {"status": self._status, "changes": self._changes})()


def test_the_coding_agent_opens_the_editor_and_follows_each_change(tmp_path, audit, monkeypatch):
    # The choreography is what is under test, not whether the CI runner happens to
    # have VS Code installed, so the editor is declared present.
    monkeypatch.setattr(coding_agent.apps, "is_installed", lambda profile: True)
    monkeypatch.setattr(coding_agent.apps, "launch", lambda *a, **k: 4242)
    repo = tmp_path / "proj"
    repo.mkdir()
    opened = []
    driver = FakeDriver()
    gateway = guard.ExternalGuard(roots=[str(repo)], approve=lambda *_: True, audit=audit)
    agent = coding_agent.ExternalCodingAgent(
        repo, driver, gateway, coder=FakeCoder(),
        opener=lambda path, line=1: opened.append((str(path), line)) or "opened",
    )
    agent.driver = type("D", (), {"available": lambda self: True,
                                  "why_unavailable": lambda self: ""})()
    result = agent.run("fix the failing test")
    assert result.status == "ok"
    assert opened[0][0] == str(repo)                       # the project first
    assert Path(opened[1][0]).parts[-2:] == ("app", "main.py")   # then the changed file
    assert any("Changed app/main.py" in step for step in result.steps)


def test_the_coding_agent_refuses_on_a_machine_that_cannot_drive_apps(tmp_path, audit):
    repo = tmp_path / "proj"
    repo.mkdir()
    gateway = guard.ExternalGuard(roots=[str(repo)], approve=lambda *_: True, audit=audit)
    agent = coding_agent.ExternalCodingAgent(
        repo, UnsupportedDriver(), gateway, coder=FakeCoder())
    result = agent.run("fix it")
    assert result.status == "blocked"
    assert "Windows" in result.error


def test_a_command_outside_the_floor_never_reaches_the_terminal(tmp_path, audit):
    repo = tmp_path / "proj"
    repo.mkdir()
    gateway = guard.ExternalGuard(roots=[str(repo)], approve=lambda *_: True, audit=audit)
    agent = coding_agent.ExternalCodingAgent(repo, FakeDriver(), gateway,
                                             coder=FakeCoder())
    with pytest.raises(guard.ApprovalDenied):
        agent.run_command("rm -rf /")
