import json

import pytest

from nova_cloud.research import (
    ResearchNotConfigured, ResearchUnavailable, search_public_web,
)


def test_public_search_normalizes_results(monkeypatch):
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit):
            return json.dumps({"results": [
                {"title": "Official docs", "url": "https://docs.example.com/start", "content": "Documentation"},
                {"title": "Bad URL", "url": "javascript:alert(1)", "content": "bad"},
                {"title": "Duplicate", "url": "https://docs.example.com/start", "content": "duplicate"},
            ]}).encode()

    monkeypatch.setenv("NOVA_SEARCH_URL", "https://search.example.com")
    monkeypatch.setattr("nova_cloud.research.urlopen", lambda *a, **k: Response())
    result = search_public_web("python documentation")
    assert result["result_count"] == 1
    assert result["results"][0]["source"] == "docs.example.com"
    assert result["results"][0]["url"].startswith("https://")
    assert "private Google" in result["notice"]


def test_search_requires_configured_https_endpoint(monkeypatch):
    monkeypatch.delenv("NOVA_SEARCH_URL", raising=False)
    with pytest.raises(ResearchNotConfigured):
        search_public_web("weather")


@pytest.mark.parametrize("endpoint", [
    "http://search.example.com",
    "https://user:password@search.example.com",
    "https://127.0.0.1",
    "https://search.example.com:8443",
])
def test_search_rejects_unsafe_endpoint(monkeypatch, endpoint):
    monkeypatch.setenv("NOVA_SEARCH_URL", endpoint)
    with pytest.raises(ResearchNotConfigured):
        search_public_web("documentation")


def test_search_bounds_query_and_limit(monkeypatch):
    monkeypatch.setenv("NOVA_SEARCH_URL", "https://search.example.com")
    with pytest.raises(ValueError):
        search_public_web("x" * 501)
    with pytest.raises(ValueError):
        search_public_web("docs", 11)


def test_search_handles_service_errors(monkeypatch):
    from urllib.error import URLError
    monkeypatch.setenv("NOVA_SEARCH_URL", "https://search.example.com")
    monkeypatch.setattr("nova_cloud.research.urlopen", lambda *a, **k: (_ for _ in ()).throw(URLError("offline")))
    with pytest.raises(ResearchUnavailable):
        search_public_web("docs")
