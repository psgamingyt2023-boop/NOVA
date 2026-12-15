"""The prompt a turn actually sends: his words, then the voice rules last."""
import pytest

from app.core import persona


def test_the_voice_card_is_short_and_concrete():
    card = persona.voice_card()
    # It goes last in every prompt, so it has to earn its length: still under a page,
    # and every line a rule rather than a description.
    assert len(card) < 2000
    assert "like a friend" in card
    assert "Never restate his question" in card
    assert "No preamble" in card
    assert "Never invent" in card


def test_the_card_carries_the_register_he_asked_for():
    card = persona.voice_card()
    # The two lines he pasted as the target, kept as the shape to copy.
    assert "Not yet, sir. Two items left in the round" in card
    assert "Sleep well, sir." in card
    # And the closing he does not want.
    assert "let me know if you need anything else" in card
    assert "Never" in card


def test_the_card_covers_the_moments_he_keeps_hitting():
    card = persona.voice_card()
    assert "When he asks how something is going" in card
    assert "what is done, what is left, what happens next" in card
    assert "When he is leaving or going to sleep" in card
    assert "When he greets you" in card
    assert "When you cannot do it" in card
    assert "Ask for one thing and wait" in card


def test_the_persona_is_trimmed_so_his_words_dominate():
    block = persona.persona_block()
    assert len(block) <= persona.MAX_PERSONA_CHARS + 40
    if len(persona.persona_text()) > persona.MAX_PERSONA_CHARS:
        assert block.endswith("[... trimmed]")


def test_the_prompt_puts_the_voice_rules_last():
    from PySide6.QtWidgets import QApplication

    from app.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        prompt = window.build_prompt("what should I have for dinner",
                                     "He likes biryani.")
        assert prompt.rstrip().endswith(persona.voice_card().strip())
        assert "what should I have for dinner" in prompt
        assert "He likes biryani." in prompt
        assert prompt.index("what should I have for dinner") < prompt.index("How to answer")
    finally:
        window.close()
        app.processEvents()
