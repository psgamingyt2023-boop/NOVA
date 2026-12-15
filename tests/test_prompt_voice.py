"""The prompt a turn actually sends: his words, then the voice rules last."""
import pytest

from app.core import persona


def test_the_voice_card_is_short_and_concrete():
    card = persona.voice_card()
    assert len(card) < 900
    assert "like a friend" in card
    assert "Never restate his question" in card
    assert "No preamble" in card
    assert "Never invent" in card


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
