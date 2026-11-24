import pytest

from nova_cloud.workspace_store import (
    WorkspaceNotFound,
    WorkspaceQuotaExceeded,
    create_project,
    get_project,
    list_projects,
)


def manifest(name="demo", content="print('hello')\n"):
    return {
        "project_name": name,
        "files": [{"path": "src/main.py", "content": content}],
    }


def test_projects_are_private_to_the_authenticated_subject(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_WORKSPACE_DB_PATH", str(tmp_path / "private" / "nova.sqlite3"))
    created = create_project("user-a", manifest())
    assert get_project("user-a", created["id"])["project_name"] == "demo"
    with pytest.raises(WorkspaceNotFound):
        get_project("user-b", created["id"])
    assert len(list_projects("user-a")) == 1
    assert list_projects("user-b") == []


def test_project_storage_enforces_per_user_count_quota(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_WORKSPACE_DB_PATH", str(tmp_path / "nova.sqlite3"))
    for index in range(50):
        create_project("user-a", manifest(name=f"demo-{index}"))
    with pytest.raises(WorkspaceQuotaExceeded, match="Project limit"):
        create_project("user-a", manifest(name="demo-over-limit"))
    # A separate account has an independent quota.
    assert create_project("user-b", manifest())["project_name"] == "demo"


def test_project_storage_enforces_per_user_byte_quota(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_WORKSPACE_DB_PATH", str(tmp_path / "nova.sqlite3"))
    import nova_cloud.workspace_store as store

    monkeypatch.setattr(store, "MAX_USER_STORAGE_BYTES", 100)
    create_project("user-a", manifest(content="x" * 80))
    with pytest.raises(WorkspaceQuotaExceeded, match="storage limit"):
        create_project("user-a", manifest(name="another", content="y" * 30))
