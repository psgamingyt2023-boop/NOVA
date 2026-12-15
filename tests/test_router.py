"""Routing one brain across three sizes, and saying why."""
from app.intelligence import router


def test_a_greeting_goes_to_the_small_model():
    decision = router.route("hi")
    assert decision.tier == router.SMALL
    assert "short greeting" in decision.reason


def test_a_short_command_goes_small():
    assert router.route("open notepad").tier == router.SMALL


def test_a_why_question_goes_to_the_big_model():
    decision = router.route("why does the installer keep failing after the update")
    assert decision.tier == router.BIG
    assert "reasoning" in decision.reason or "code" in decision.reason


def test_code_goes_to_the_big_model():
    decision = router.route("write a python function that parses this log file")
    assert decision.tier == router.BIG
    assert "code" in decision.reason


def test_something_he_said_before_pulls_the_big_model():
    decision = router.route("what did I say about it", retrieved=True)
    assert decision.tier == router.BIG
    assert "said before" in decision.reason


def test_a_correction_pulls_the_big_model():
    decision = router.route("no, the other one", corrected=True)
    assert decision.tier == router.BIG
    assert "corrected" in decision.reason


def test_an_ordinary_question_takes_the_middle():
    decision = router.route("what is on my calendar tomorrow afternoon then")
    assert decision.tier == router.MIDDLE
    assert "balance" in decision.reason


def test_a_long_question_takes_the_big_model():
    decision = router.route("tell me " + " and ".join(["this"] * 45))
    assert decision.tier == router.BIG


def test_it_falls_back_when_the_big_model_is_not_installed():
    decision = router.route("why is this happening", installed=[router.SMALL, router.MIDDLE])
    assert decision.tier == router.MIDDLE
    assert "fell back" in decision.reason


def test_the_debug_line_names_the_model_and_the_reason():
    line = router.describe(router.route("hi"))
    assert line.startswith("Answered by the 1.5B model: ")
    assert line.endswith(".")
