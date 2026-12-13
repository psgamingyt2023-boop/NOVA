from app.repositories.knowledge import (
    RepositoryKnowledge, _is_allowed_file, _parse_github_url,
)


def test_parse_github_repository_url():
    assert _parse_github_url("https://github.com/owner/project.git") == ("owner", "project")


def test_reject_non_github_and_invalid_paths():
    for url in (
        "http://github.com/owner/repo",
        "https://gitlab.com/owner/repo",
        "https://github.com/owner/repo/tree/main",
        "https://github.com/owner/repo?token=secret",
    ):
        try:
            _parse_github_url(url)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected rejection: {url}")


def test_file_filter_excludes_secrets_and_binary_files():
    assert _is_allowed_file("src/main.py", 1200)
    assert _is_allowed_file("README.md", 400)
    assert not _is_allowed_file(".env", 200)
    assert not _is_allowed_file("config/credentials.json", 200)
    assert not _is_allowed_file("node_modules/pkg/index.js", 200)
    assert not _is_allowed_file("image.png", 200)
    assert not _is_allowed_file("src/huge.py", 999999)


def test_repository_index_search_and_remove(tmp_path):
    index = RepositoryKnowledge(tmp_path / "repos.sqlite3")
    with index._connect() as db:
        db.execute(
            "INSERT INTO repositories(full_name,url,default_branch,indexed_files,indexed_bytes) "
            "VALUES(?,?,?,?,?)",
            ("owner/repo", "https://github.com/owner/repo", "main", 1, 100),
        )
        db.execute(
            "INSERT INTO repository_files(full_name,path,content) VALUES(?,?,?)",
            ("owner/repo", "src/agent.py", "def coordinate_desktop_task(): return True"),
        )
        db.execute(
            "INSERT INTO repository_fts(full_name,path,content) VALUES(?,?,?)",
            ("owner/repo", "src/agent.py", "def coordinate_desktop_task(): return True"),
        )
    context = index.search_context("coordinate desktop task")
    assert "owner/repo" in context
    assert "src/agent.py" in context
    assert index.remove_repository("owner/repo")
    assert index.list_repositories() == []
