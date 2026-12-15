"""What he said a few turns ago is still known a few turns later."""
import pytest

from app.core.conversation import ConversationStore


@pytest.fixture()
def store(tmp_path):
    return ConversationStore(tmp_path / "conversation.sqlite3")


def test_a_promise_three_turns_back_is_still_in_the_prompt(store):
    store.add_turn("user", "I will upload some files into it")
    store.add_turn("assistant", "Okay, Sir. I will wait for them.")
    store.add_turn("user", "cool")
    store.add_turn("assistant", "Right.")
    store.add_turn("user", "what is the weather")
    store.add_turn("assistant", "I cannot see the weather without a key.")
    # Several turns later, the same words he used earlier still reach the model.
    block = store.context_block("check")
    assert "upload some files" in block
    assert "Still open" in block
    assert "do not ask" in block


def test_it_survives_a_restart(tmp_path):
    path = tmp_path / "conversation.sqlite3"
    first = ConversationStore(path)
    first.add_turn("user", "I will upload some files into it")
    first.add_turn("assistant", "Okay, Sir. I will wait for them.")
    first.close()
    second = ConversationStore(path)
    block = second.context_block("check")
    assert "upload some files" in block


def test_the_debug_line_says_what_went_in(store):
    store.add_turn("user", "I will upload some files into it")
    store.add_turn("assistant", "Okay.")
    store.context_block("check")
    line = store.debug_line()
    assert line.startswith("Context: 2 recent turns")
    assert "1 open thread" in line


def test_trimming_old_turns_does_not_lose_the_thread(store):
    store.add_turn("user", "I will upload some files into it")
    for index in range(30):
        store.add_turn("user", "filler %d" % index)
        store.add_turn("assistant", "noted %d" % index)
    block = store.context_block("check")
    assert "upload some files" in block, "the promise was lost when turns were trimmed"
    assert "filler 0" not in block, "old turns should be trimmed from the prompt"


def test_a_thread_closes_when_he_says_it_is_done(store):
    store.add_turn("user", "I will upload some files into it")
    store.add_turn("assistant", "Okay, Sir.")
    assert store.open_threads("check")
    store.add_turn("user", "I uploaded the files now")
    assert store.open_threads("check") == []


def test_the_same_promise_twice_is_one_thread(store):
    store.add_turn("user", "I will upload some files into it")
    store.add_turn("user", "I will upload some files into it")
    assert len(store.open_threads("")) == 1


def test_nova_waiting_for_something_is_a_thread_too(store):
    store.add_turn("assistant", "I will wait for the uploads, sir.")
    threads = store.open_threads("check")
    assert threads and threads[0]["kind"] == "nova_waiting"


def test_an_ordinary_sentence_is_not_a_promise(store):
    store.add_turn("user", "the build is slow")
    assert store.open_threads("") == []


def test_a_thread_sharing_words_with_this_turn_comes_first(store):
    store.add_turn("user", "I will upload some files into it")
    store.add_turn("user", "I will call the bank tomorrow")
    threads = store.open_threads("did the bank call happen")
    assert "bank" in threads[0]["text"]
