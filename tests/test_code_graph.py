"""The graph has to answer the only question that matters: what breaks."""
import textwrap

import pytest

from app.coding.code_graph import build_graph, language_of, names_in


@pytest.fixture()
def project(tmp_path):
    (tmp_path / "app" / "core").mkdir(parents=True)
    (tmp_path / "app" / "api").mkdir(parents=True)
    (tmp_path / "web").mkdir()
    (tmp_path / "app" / "core" / "auth.py").write_text(textwrap.dedent('''
        import hashlib


        def validate_token(token):
            return bool(token)


        def login(user, token):
            if not validate_token(token):
                return None
            return user


        class Session:
            def refresh(self, token):
                return validate_token(token)
    '''), encoding="utf-8")
    (tmp_path / "app" / "api" / "routes.py").write_text(textwrap.dedent('''
        from app.core.auth import validate_token


        def handle_request(request):
            return validate_token(request.token)
    '''), encoding="utf-8")
    (tmp_path / "web" / "client.js").write_text(textwrap.dedent('''
        import { fetchUser } from "./api";

        function renderUser(id) {
          return fetchUser(id);
        }
    '''), encoding="utf-8")
    return tmp_path


def test_a_symbol_is_located_precisely(project):
    graph = build_graph(project)
    definitions = graph.definitions("validate_token")
    assert definitions
    assert definitions[0].file == "app/core/auth.py"
    assert definitions[0].line == 5


def test_the_callers_are_found_across_files(project):
    graph = build_graph(project)
    callers = {symbol.key for symbol in graph.callers_of("validate_token")}
    assert "login" in callers
    assert "handle_request" in callers
    assert "Session.refresh" in callers


def test_impact_names_the_files_that_feel_the_change(project):
    graph = build_graph(project)
    impact = graph.impact("validate_token")
    assert "app/api/routes.py" in impact["files"]
    assert "app/core/auth.py" in impact["files"]


def test_the_rendered_block_is_readable_and_short(project):
    graph = build_graph(project)
    text = graph.render(["validate_token"])
    assert "validate_token" in text
    assert "called by" in text
    assert "handle_request" in text
    assert len(text) < 1800


def test_imports_are_recorded(project):
    graph = build_graph(project)
    assert "app.core.auth.validate_token" in graph.imports["app/api/routes.py"]


def test_a_javascript_project_is_marked_as_pattern_only(project):
    graph = build_graph(project)
    assert graph.exact is False
    assert graph.definitions("renderUser")
    assert "fetchUser" in graph.calls.get("renderUser", set())


def test_the_cache_is_used_and_invalidated(project):
    first = build_graph(project)
    second = build_graph(project)
    assert second.built_at == first.built_at  # came from the cache

    target = project / "app" / "core" / "auth.py"
    target.write_text(target.read_text() + "\n\ndef logout(token):\n    return validate_token(token)\n")
    third = build_graph(project)
    assert third.built_at != first.built_at
    assert {symbol.key for symbol in third.callers_of("validate_token")} >= {"logout"}


def test_a_broken_file_does_not_stop_the_graph(project):
    (project / "app" / "broken.py").write_text("def oops(:\n    pass\n", encoding="utf-8")
    graph = build_graph(project)
    assert any("broken.py" in note for note in graph.unresolved)
    assert graph.definitions("validate_token")


def test_languages_and_names():
    assert language_of("a/b.py") == "python"
    assert language_of("a/b.tsx") == "tsx"
    assert language_of("a/b.txt") is None
    assert "validate_token" in names_in("please change validate_token to expire")
