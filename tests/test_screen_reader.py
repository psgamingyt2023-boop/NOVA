"""The screen reader has to be honest about which way it read the screen.

What these tests can prove: the order the two paths are tried in, the sentence
the user gets when neither works, and that the tool is registered read-only so
looking at the screen never asks for approval.

What they cannot prove: that Windows OCR actually returns text on his machine,
or that a vision provider answers about a real screenshot. Those need the real
Windows box and a real key, so they are reported as unproven, not as passing.
"""
from __future__ import annotations

import pytest

from app.brain import desktop_tools
from app.intelligence import screen_reader, vision

PNG = b"\x89PNG\r\n\x1a\nfake"


def _no_key(monkeypatch):
    monkeypatch.setattr(vision, "vision_provider", lambda: "")


def _key(monkeypatch, name="gemini"):
    monkeypatch.setattr(vision, "vision_provider", lambda: name)


def test_a_screen_that_cannot_be_captured_says_so(monkeypatch):
    _key(monkeypatch)
    with pytest.raises(screen_reader.ScreenReadError) as error:
        screen_reader.read_screen(capture=lambda: b"")
    assert "could not take a picture" in str(error.value)


def test_the_vision_key_is_asked_first(monkeypatch):
    _key(monkeypatch, "gemini")
    asked = {}

    def ask(image, mime, question):
        asked.update(image=image, mime=mime, question=question)
        return {"error_line": "The build failed", "cause": "a test did not pass",
                "file": "", "project": "", "fix": "", "provider": "gemini"}

    result = screen_reader.read_screen("what failed?", capture=lambda: PNG, ask=ask)
    assert result["source"] == "vision"
    assert result["provider"] == "gemini"
    assert result["answer"] == "The build failed. a test did not pass."
    assert asked["mime"] == "image/png"
    assert asked["question"] == "what failed?"


def test_an_empty_question_still_asks_for_a_summary(monkeypatch):
    _key(monkeypatch)
    seen = {}

    def ask(image, mime, question):
        seen["question"] = question
        return {"error_line": "A browser window", "provider": "gemini"}

    screen_reader.read_screen("", capture=lambda: PNG, ask=ask)
    assert seen["question"] == screen_reader.SCREEN_QUESTION


def test_a_failing_reader_falls_back_to_windows_ocr(monkeypatch):
    _key(monkeypatch)

    def ask(image, mime, question):
        raise RuntimeError("provider timed out")

    result = screen_reader.read_screen(
        capture=lambda: PNG, ask=ask, ocr=lambda image: "Error: disk full")
    assert result["source"] == "local-ocr"
    assert result["answer"] == "Error: disk full"
    assert "Windows OCR" in result["note"]


def test_a_failing_reader_with_no_ocr_text_says_both(monkeypatch):
    _key(monkeypatch)

    def ask(image, mime, question):
        raise RuntimeError("provider timed out")

    with pytest.raises(screen_reader.ScreenReadError) as error:
        screen_reader.read_screen(capture=lambda: PNG, ask=ask, ocr=lambda image: "")
    assert "provider timed out" in str(error.value)
    assert "found no text" in str(error.value)


def test_with_no_key_the_screen_is_read_offline(monkeypatch):
    _no_key(monkeypatch)
    result = screen_reader.read_screen(
        capture=lambda: PNG, ocr=lambda image: "File  Edit  View")
    assert result["source"] == "local-ocr"
    assert "offline" in result["note"]


def test_with_no_key_and_no_ocr_the_answer_names_the_fix(monkeypatch):
    _no_key(monkeypatch)
    with pytest.raises(screen_reader.ScreenReadError) as error:
        screen_reader.read_screen(capture=lambda: PNG, ocr=lambda image: "")
    assert "Gemini" in str(error.value)


def test_reading_the_screen_never_needs_approval():
    registry = desktop_tools.build_desktop_registry(include_actions=False)
    spec = registry.get("read_screen") if hasattr(registry, "get") else None
    if spec is None:
        spec = next(s for s in desktop_tools.DESKTOP_TOOLS if s.name == "read_screen")
    from app.brain.contracts import Risk

    assert spec.risk is Risk.READ_ONLY


def test_the_tool_passes_the_question_through_and_reports_the_note(monkeypatch):
    seen = {}

    def fake_read(question=""):
        seen["question"] = question
        return {"answer": "Notepad is open", "source": "local-ocr",
                "note": "Read offline by Windows OCR"}

    monkeypatch.setattr(screen_reader, "read_screen", fake_read)
    answer = desktop_tools._read_screen(question="what app is open?")
    assert seen["question"] == "what app is open?"
    assert answer.startswith("Notepad is open")
    assert "Read offline" in answer


def test_an_overlong_question_is_refused_not_truncated():
    with pytest.raises(ValueError):
        desktop_tools._validate_screen_question({"question": "x" * 301})
