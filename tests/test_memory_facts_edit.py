"""He can read what NOVA remembers, correct it, and take it back."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.memory.store import LocalFactStore
from ultron.server.api_routes import memory_router


@pytest.fixture()
def store(tmp_path: Path) -> LocalFactStore:
    made = LocalFactStore(tmp_path / "facts.jsonl")
    made.add("He is studying computer science", source="auto")
    made.add("He likes filter coffee", source="auto")
    return made


def test_deleting_one_entry_removes_exactly_that_one(store: LocalFactStore) -> None:
    assert store.forget("He likes filter coffee") is True

    left = [fact.text for fact in store.list()]
    assert left == ["He is studying computer science"]


def test_deleting_something_it_does_not_hold_says_so(store: LocalFactStore) -> None:
    assert store.forget("He owns a boat") is False
    assert store.count() == 2


def test_a_delete_is_not_a_prefix_match(store: LocalFactStore) -> None:
    assert store.forget("He likes") is False
    assert store.count() == 2


def test_correcting_an_entry_changes_it_in_place(store: LocalFactStore) -> None:
    assert store.update("He likes filter coffee", "He likes black coffee") is True

    texts = [fact.text for fact in store.list()]
    assert texts == ["He is studying computer science", "He likes black coffee"]


def test_a_correction_that_would_duplicate_another_entry_is_refused(store: LocalFactStore) -> None:
    assert store.update("He likes filter coffee", "He is studying computer science") is False
    assert store.count() == 2


def test_correcting_something_it_does_not_hold_says_so(store: LocalFactStore) -> None:
    assert store.update("He owns a boat", "He owns a yacht") is False


def test_both_changes_survive_a_reload(store: LocalFactStore, tmp_path: Path) -> None:
    store.forget("He likes filter coffee")
    store.add("He is learning Hinglish", source="auto")
    store.update("He is studying computer science", "He is studying computer science and design")

    reopened = LocalFactStore(tmp_path / "facts.jsonl")

    assert sorted(fact.text for fact in reopened.list()) == [
        "He is learning Hinglish",
        "He is studying computer science and design",
    ]


class FakeService:
    """The two calls the routes make, on the real store."""

    def __init__(self, store: LocalFactStore) -> None:
        self.store = store

    def forget_fact(self, text: str) -> bool:
        return self.store.forget(text)

    def update_fact(self, text: str, new_text: str) -> bool:
        return self.store.update(text, new_text)


@pytest.fixture()
def client(store: LocalFactStore) -> TestClient:
    app = FastAPI()
    app.include_router(memory_router)
    app.state.memory_service = FakeService(store)
    return TestClient(app)


def test_the_route_deletes_one_entry(client: TestClient, store: LocalFactStore) -> None:
    response = client.post("/v1/memory/facts/forget", json={"text": "He likes filter coffee"})

    assert response.status_code == 200
    assert [fact.text for fact in store.list()] == ["He is studying computer science"]


def test_the_route_says_404_for_something_it_does_not_hold(client: TestClient) -> None:
    response = client.post("/v1/memory/facts/forget", json={"text": "He owns a boat"})

    assert response.status_code == 404
    assert "not holding anything" in response.json()["detail"]


def test_the_route_corrects_one_entry(client: TestClient, store: LocalFactStore) -> None:
    response = client.post(
        "/v1/memory/facts/update",
        json={"text": "He likes filter coffee", "new_text": "He likes black coffee"},
    )

    assert response.status_code == 200
    assert "He likes black coffee" in [fact.text for fact in store.list()]
