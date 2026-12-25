"""The prompt has to carry the rules that keep answers short and actions unguessed."""
from app.core.personality import SYSTEM_PERSONALITY


def test_the_answer_shape_rules_are_in_the_prompt():
    assert "Lead with the answer" in SYSTEM_PERSONALITY
    assert "No headings" in SYSTEM_PERSONALITY


def test_it_is_told_not_to_guess_a_value_an_action_needs():
    assert "Never guess a value a tool needs" in SYSTEM_PERSONALITY
    assert "ask which one" in SYSTEM_PERSONALITY


def test_it_asks_at_most_one_question():
    assert "Ask at most one question" in SYSTEM_PERSONALITY
