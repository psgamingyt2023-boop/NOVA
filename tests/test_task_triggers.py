"""He should not have to know the word "run" to get a job done.

An autonomous run only ever started from "/run", "run", "task:" or a sentence with
"and then" in it. That is why it looked like NOVA could not do tasks: the sentence he
would naturally say was answered as conversation instead.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture()
def goal():
    from app.ui.main_window import MainWindow

    window = MainWindow.__new__(MainWindow)      # the method only reads class constants
    return lambda text: MainWindow.task_goal_from_prompt(window, text)


def test_a_plain_sequence_of_two_actions_is_a_job(goal):
    for phrase in (
        "open chrome and search for flights to delhi",
        "move all the pdfs from downloads to documents and rename them",
        "download the invoice and save it in documents",
    ):
        assert goal(phrase) == phrase, phrase


def test_an_explicit_prefix_still_works(goal):
    assert goal("run open chrome and go to gmail") == "open chrome and go to gmail"
    assert goal("task: tidy my downloads") == "tidy my downloads"


def test_ordinary_conversation_never_becomes_a_plan(goal):
    for phrase in (
        "what is the weather like today",
        "who won the match last night",
        "tell me a joke about cats and dogs",
        "why is my laptop so slow these days",
        "how do I open a bank account in india",
    ):
        assert goal(phrase) == "", phrase


def test_one_action_on_its_own_is_a_command_not_a_plan(goal):
    # "open chrome" is handled by the app launcher, and "type hello" by the keyboard
    # path. Turning either into a plan would put a dialog in front of a one-liner.
    assert goal("open chrome") == ""
    assert goal("type hello") == ""
