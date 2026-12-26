"""A command has to end in an action, not in a paragraph about one.

What these tests prove: the action gate recognises ordinary commands, an installed
app can be named the way he says it, and the approval round runs exactly the calls
he approved and nothing when he says no.

What they cannot prove: that Chrome exists on his PC, or that the tool actually
opened it. Those need his machine.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from app.brain.contracts import ToolCall
from app.brain.desktop_tools import _validate_open_app
from app.brain.tool_router import looks_actionable


@pytest.mark.parametrize("text", [
    "open chrome",
    "play something",
    "remind me at six",
    "find my resume",
    "can you mute it",
    "please turn the volume down",
    "close this window",
    "take a screenshot",
    "email rahul that I am late",
    "what's on my screen",
])
def test_ordinary_commands_are_treated_as_commands(text):
    assert looks_actionable(text) is True


@pytest.mark.parametrize("text", [
    "what is the capital of france",
    "explain quantum tunnelling simply",
    "who won the match yesterday",
    "good night",
])
def test_a_question_is_not_a_command(text):
    assert looks_actionable(text) is False


def test_an_installed_app_can_be_named_the_way_he_says_it(monkeypatch):
    from app.platform import app_index

    monkeypatch.setattr(app_index, "resolve_app",
                        lambda name, index=None: r"C:\shortcuts\Google Chrome.lnk"
                        if name == "chrome" else None)
    assert _validate_open_app({"target": "Chrome"}) == {"target": "chrome"}
    with pytest.raises(ValueError):
        _validate_open_app({"target": "definitely-not-installed"})


def _window(tmp_path, monkeypatch):
    from PySide6.QtCore import QStandardPaths

    QStandardPaths.setTestModeEnabled(True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NOVA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("NOVA_SKIP_DEFERRED_STARTUP", "1")
    QApplication.instance() or QApplication([])
    from PySide6.QtCore import QSettings

    QSettings("NOVA", "NOVA").clear()
    from app.ui.main_window import MainWindow

    return MainWindow()


def _registry_with(handler):
    from app.brain.contracts import Risk, ToolSpec
    from app.brain.orchestrator import ToolRegistry

    registry = ToolRegistry()
    registry.register(ToolSpec(
        name="open_app", description="test", risk=Risk.REVERSIBLE,
        validate=lambda args: {"target": str(args.get("target", ""))},
        handler=handler,
        parameters={"type": "object", "properties": {}},
    ))
    return registry


def test_yes_runs_the_call_and_says_what_happened(tmp_path, monkeypatch):
    window = _window(tmp_path, monkeypatch)
    ran = []
    registry = _registry_with(lambda target: ran.append(target) or "Opening Chrome.")
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    try:
        window.on_ai_needs_approval([ToolCall("c1", "open_app", {"target": "chrome"})],
                                    registry)
        assert ran == ["chrome"]
        assert "Opening Chrome." in window.chat_view.toPlainText()
    finally:
        window.close()


def test_no_runs_nothing_and_says_so(tmp_path, monkeypatch):
    window = _window(tmp_path, monkeypatch)
    ran = []
    registry = _registry_with(lambda target: ran.append(target) or "Opening Chrome.")
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.No)
    try:
        window.on_ai_needs_approval([ToolCall("c1", "open_app", {"target": "chrome"})],
                                    registry)
        assert ran == []
        assert "did not do it" in window.chat_view.toPlainText()
    finally:
        window.close()


def test_a_failing_action_is_reported_not_swallowed(tmp_path, monkeypatch):
    window = _window(tmp_path, monkeypatch)

    def boom(target):
        raise OSError("no such app")

    registry = _registry_with(boom)
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    try:
        window.on_ai_needs_approval([ToolCall("c1", "open_app", {"target": "chrome"})],
                                    registry)
        assert "no such app" in window.chat_view.toPlainText()
    finally:
        window.close()


def test_the_question_reads_like_a_sentence():
    from app.ui.main_window import MainWindow

    call = ToolCall("c1", "open_app", {"target": "chrome"})
    described = MainWindow._describe_call(MainWindow.__new__(MainWindow), call)
    assert described == "open chrome"


def test_the_chat_brain_is_given_the_action_tools():
    """Before this, chat could not act at all: the registry excluded every tool that
    changes the PC, so an action-shaped turn ended in a paragraph."""
    from app.brain.desktop_tools import build_desktop_registry

    names = [spec["name"] for spec in build_desktop_registry(include_actions=True).schemas()]
    for expected in ("open_app", "open_website", "type_text", "click_screen", "read_screen"):
        assert expected in names


def test_a_pending_action_is_asked_about_not_reported_as_a_failure():
    """The worker used to emit `failed` with a pointer to another tab. It has to ask."""
    import inspect

    from app.intelligence import worker

    source = inspect.getsource(worker.AIRequestWorker)
    assert "needs_approval.emit" in source
    assert "desktop task tab" not in source


def test_a_missing_wake_model_does_not_claim_a_listener_exists(tmp_path, monkeypatch):
    """The old message said "using the fallback listener" and started nothing."""
    window = _window(tmp_path, monkeypatch)
    try:
        window._enable_fallback_listener()
        assert window.settings.value("voice/wake_fallback", True, bool) is False
        assert "fallback listener" not in window.status.text()
        assert window.voice_enabled.isChecked() is False
        assert "wake-word model is not" in window.voice_status.text()
    finally:
        window.close()


def test_an_action_turn_carries_the_conversation_so_far():
    """The action path used to reach the model with only the identity line and the
    current sentence, so "open it" had nothing to point at."""
    from app.brain import NOVABrain

    seen = {}

    class Router:
        def complete(self, role, messages, tools):
            from app.brain.contracts import ModelResponse

            seen["messages"] = [dict(m) for m in messages]
            return ModelResponse(text="fine")

    brain = NOVABrain(Router(), tools=None)
    brain.seed_conversation("desktop-chat", [
        {"role": "user", "content": "which browser do I use"},
        {"role": "assistant", "content": "Chrome, sir."},
    ])
    from app.brain import BrainRequest

    brain.respond(BrainRequest("open it", conversation_id="desktop-chat", channel="chat"))
    roles = [message["role"] for message in seen["messages"]]
    assert roles[:4] == ["system", "user", "assistant", "user"]
    assert seen["messages"][1]["content"] == "which browser do I use"


def test_two_actions_in_one_turn_both_run_and_both_are_reported(tmp_path, monkeypatch):
    """The model can ask for two calls at once. Both have to happen, and the user has
    to see both results, not just the last one."""
    window = _window(tmp_path, monkeypatch)
    ran = []
    registry = _registry_with(lambda target: ran.append(target) or "Opened " + target + ".")
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    try:
        window.on_ai_needs_approval(
            [ToolCall("c1", "open_app", {"target": "chrome"}),
             ToolCall("c2", "open_app", {"target": "notepad"})], registry)
        assert ran == ["chrome", "notepad"]
        text = window.chat_view.toPlainText()
        assert "Opened chrome." in text and "Opened notepad." in text
    finally:
        window.close()


def test_a_tool_that_returns_nothing_still_says_something(tmp_path, monkeypatch):
    window = _window(tmp_path, monkeypatch)
    registry = _registry_with(lambda target: None)
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    try:
        window.on_ai_needs_approval([ToolCall("c1", "open_app", {"target": "chrome"})],
                                    registry)
        assert "Done, sir." in window.chat_view.toPlainText()
    finally:
        window.close()


def test_one_failing_action_does_not_stop_the_next(tmp_path, monkeypatch):
    window = _window(tmp_path, monkeypatch)
    ran = []

    def handler(target):
        ran.append(target)
        if target == "chrome":
            raise OSError("chrome is not installed")
        return "Opened notepad."

    registry = _registry_with(handler)
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    try:
        window.on_ai_needs_approval(
            [ToolCall("c1", "open_app", {"target": "chrome"}),
             ToolCall("c2", "open_app", {"target": "notepad"})], registry)
        text = window.chat_view.toPlainText()
        assert ran == ["chrome", "notepad"]
        assert "chrome is not installed" in text
        assert "Opened notepad." in text
    finally:
        window.close()
