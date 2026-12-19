"""He speaks Hinglish. "Chrome kholo" recognised perfectly is still not a command.

The recogniser is an English model, so the words it hears are English ones, but he puts
them in Hinglish order. These tests hold that translation down, and hold it to leaving
ordinary speech alone.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.voice.commands import normalize_command
from app.voice.listener import is_wake_phrase


def test_the_verb_goes_to_the_front_where_nova_expects_it():
    assert normalize_command("google chrome kholo") == "open google chrome"
    assert normalize_command("notepad khol do") == "open notepad"
    assert normalize_command("music band karo") == "close music"
    assert normalize_command("downloads dikhao") == "show downloads"
    assert normalize_command("invoice khojo") == "search for invoice"
    assert normalize_command("gaana chalao") == "play gaana"
    assert normalize_command("report bhejo") == "send report"


def test_ordinary_speech_is_untouched():
    for phrase in (
        "what is on my calendar today",
        "open google chrome",          # already English: left exactly as it is
        "how do i close a window",
        "explain closures in python",
        "",
    ):
        assert normalize_command(phrase) == phrase


def test_the_wake_word_survives_his_accent():
    # His own recording came back as "he nova"; that has to open the window.
    for phrase in ("hey nova", "he nova", "hay nova", "hey noah", "he nova open notepad"):
        assert is_wake_phrase(phrase), phrase
    # And ordinary speech must not.
    for phrase in ("he said he would", "the nova project", "hello there"):
        assert not is_wake_phrase(phrase), phrase
