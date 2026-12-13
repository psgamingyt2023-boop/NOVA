"""Reading a screenshot: the answer shape, the provider choice, the refusal."""
import pytest

from app.intelligence import vision
from app.intelligence.providers import ProviderNotConfigured


def test_answer_is_pulled_out_of_a_fenced_block():
    text = 'Here you go:\n```json\n{"error_line": "ModuleNotFoundError: requests", ' \
           '"cause": "The package is not installed", "file": "app/main.py", ' \
           '"project": "nova", "fix": "pip install requests"}\n```'
    result = vision._as_json(text)
    assert result["error_line"] == "ModuleNotFoundError: requests"
    assert result["file"] == "app/main.py"
    assert result["fix"] == "pip install requests"


def test_a_model_that_ignores_the_shape_still_gives_one_line():
    result = vision._as_json("The screen shows a Windows activation warning.\nSecond line.")
    assert result["error_line"] == "The screen shows a Windows activation warning."
    assert result["cause"] == ""


def test_missing_fields_become_empty_strings_not_none():
    result = vision._as_json('{"error_line": "x"}')
    assert result == {"error_line": "x", "cause": "", "file": "", "project": "", "fix": ""}


def test_one_line_joins_the_error_and_the_cause():
    line = vision.one_line({"error_line": "ImportError: no module named yaml.",
                            "cause": "PyYAML is not installed."})
    assert line == "ImportError: no module named yaml. PyYAML is not installed."


def test_one_line_never_returns_nothing():
    assert vision.one_line({}).endswith(".")


def test_no_key_means_no_vision_provider(monkeypatch):
    monkeypatch.setattr(vision, "get_secret", lambda name: None)
    assert vision.vision_provider() == ""
    with pytest.raises(ProviderNotConfigured):
        vision.read_screenshot(b"\x89PNG\r\n\x1a\n")


def test_gemini_is_preferred_when_it_is_the_one_connected(monkeypatch):
    monkeypatch.setattr(
        vision, "get_secret",
        lambda name: "k" if name == "GEMINI_API_KEY" else None)
    assert vision.vision_provider() == "gemini"


def test_the_image_actually_reaches_the_provider(monkeypatch):
    monkeypatch.setattr(
        vision, "get_secret",
        lambda name: "k" if name == "GEMINI_API_KEY" else None)
    seen = {}

    def fake(image, mime, prompt):
        seen["bytes"] = image
        seen["mime"] = mime
        seen["prompt"] = prompt
        return '{"error_line": "ImportError", "cause": "missing package", "file": "", "project": "", "fix": "install it"}'

    monkeypatch.setitem(vision._ASK, "gemini", fake)
    result = vision.read_screenshot(b"png-bytes", "image/png", "why did this happen")
    assert seen["bytes"] == b"png-bytes"
    assert seen["mime"] == "image/png"
    assert "why did this happen" in seen["prompt"]
    assert result["provider"] == "gemini"
    assert result["error_line"] == "ImportError"


def test_an_oversized_screenshot_is_refused_before_any_upload(monkeypatch):
    monkeypatch.setattr(vision, "get_secret", lambda name: "k")
    with pytest.raises(ValueError):
        vision.read_screenshot(b"x" * (vision.MAX_IMAGE_BYTES + 1))
