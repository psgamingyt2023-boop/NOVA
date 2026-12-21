"""One brain: it routes, it manages memory, and it degrades out loud."""
import pytest

from app.intelligence import local_brain


class FakeServer:
    """Stands in for a running llama-server."""

    instances = []

    def __init__(self, model, base=None):
        self.model = model
        self.process = object()
        self.draft = None
        self.asked = []
        FakeServer.instances.append(self)

    def chat_stream(self, prompt, history=None, timeout=120.0, max_tokens=512,
                    on_delta=None):
        text = self.chat(prompt, history=history)
        if on_delta and text:
            on_delta(text)
        return text

    def start(self, timeout=60, draft_model=None):
        self.draft = draft_model
        return True

    def chat(self, prompt, history=None, **kwargs):
        self.asked.append(prompt)
        return "answer from " + self.model.key

    def stop(self):
        self.process = None


@pytest.fixture()
def pool(monkeypatch):
    FakeServer.instances = []
    monkeypatch.setattr(local_brain, "LocalBrain", FakeServer)
    monkeypatch.setattr(
        local_brain, "installed_models",
        lambda base=None: [local_brain.MODELS[key] for key in ("big", "smart", "fast")])
    monkeypatch.setattr(local_brain, "is_installed", lambda model, base=None: True)
    monkeypatch.setattr(local_brain, "available_ram_gb", lambda: 32.0)
    monkeypatch.setattr(local_brain, "fits", lambda model, ram_gb=None: True)
    return local_brain.BrainPool()


def test_a_greeting_is_answered_by_the_small_model(pool):
    answer = pool.answer("hi")
    assert answer.tier == "fast"
    assert answer.text == "answer from fast"
    assert answer.speculative is False


def test_a_hard_question_is_answered_by_the_big_model_with_the_small_one_drafting(pool):
    answer = pool.answer("why does my python script crash on the second run")
    assert answer.tier == "big"
    assert answer.text == "answer from big"
    assert answer.speculative is True, "the small model should draft for the big one"
    big_server = [server for server in FakeServer.instances if server.model.key == "big"][-1]
    assert big_server.draft is not None and big_server.draft.key == "fast"


def test_a_big_model_that_does_not_fit_degrades_and_says_so(pool, monkeypatch):
    monkeypatch.setattr(
        local_brain, "fits", lambda model, ram_gb=None: model.key != "big")
    answer = pool.answer("why is this happening")
    assert answer.tier == "smart"
    assert "does not have that free" in answer.note
    assert "3B" in answer.note or "Smart" in answer.note


def test_no_speculation_when_there_is_no_memory_headroom(pool, monkeypatch):
    monkeypatch.setattr(local_brain, "available_ram_gb", lambda: 5.0)
    answer = pool.answer("explain how this works please")
    assert answer.tier == "big"
    assert answer.speculative is False


def test_only_one_big_model_is_kept_loaded(pool):
    pool.answer("hi")
    pool.answer("why does this happen")
    pool.answer("explain the tradeoff here")
    loaded_big = [key for key, server in pool.servers.items()
                  if server.process is not None and key == "big"]
    assert len(loaded_big) <= 1


def test_with_nothing_installed_it_says_so_instead_of_crashing(pool, monkeypatch):
    monkeypatch.setattr(local_brain, "installed_models", lambda base=None: [])
    with pytest.raises(RuntimeError) as error:
        pool.answer("hi")
    assert "installed" in str(error.value)
