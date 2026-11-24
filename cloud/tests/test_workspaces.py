import pytest

from nova_cloud.workspaces import WorkspaceValidationError, validate_project_bundle


def bundle(files=None):
    return {
        "project_name": "nova-demo",
        "files": files if files is not None else [
            {"path": "src/main.py", "content": "print('hello')\n"},
            {"path": "README.md", "content": "# Demo\n"},
        ],
    }


def test_valid_bundle_is_normalized_without_execution():
    result = validate_project_bundle(bundle())
    assert result["project_name"] == "nova-demo"
    assert result["file_count"] == 2
    assert result["execution_enabled"] is False
    assert result["total_bytes"] > 0


@pytest.mark.parametrize("path", [
    "../outside.txt",
    "/etc/passwd",
    "C:/Windows/win.ini",
    "src\\..\\outside.txt",
    ".git/config",
    "node_modules/pkg/index.js",
    ".env",
    ".env.production",\n    ".envrc",\n    ".npmrc",
    "secrets.json",
    "private/key.pem",
    "private/id_rsa",
])
def test_bundle_rejects_unsafe_paths(path):
    with pytest.raises(WorkspaceValidationError):
        validate_project_bundle(bundle([{"path": path, "content": "no"}]))


def test_bundle_rejects_duplicate_and_case_colliding_paths():
    with pytest.raises(WorkspaceValidationError, match="duplicate"):
        validate_project_bundle(bundle([
            {"path": "src/App.py", "content": "a"},
            {"path": "src/app.py", "content": "b"},
        ]))


def test_bundle_rejects_unexpected_file_fields():
    with pytest.raises(WorkspaceValidationError, match="only path and content"):
        validate_project_bundle(bundle([
            {"path": "main.py", "content": "print(1)", "executable": True},
        ]))


def test_bundle_rejects_binary_content():
    with pytest.raises(WorkspaceValidationError, match="UTF-8 text"):
        validate_project_bundle(bundle([
            {"path": "image.png", "content": b"binary"},
        ]))


def test_bundle_rejects_oversized_file():
    with pytest.raises(WorkspaceValidationError, match="per-file"):
        validate_project_bundle(bundle([
            {"path": "large.txt", "content": "x" * 512_001},
        ]))


def test_bundle_rejects_too_many_files():
    files = [{"path": f"file-{i}.txt", "content": "x"} for i in range(201)]
    with pytest.raises(WorkspaceValidationError, match="between 1 and 200"):
        validate_project_bundle(bundle(files))


def test_bundle_rejects_invalid_project_name_and_top_level_fields():
    invalid_name = bundle()
    invalid_name["project_name"] = "../oops"
    with pytest.raises(WorkspaceValidationError, match="Project name"):
        validate_project_bundle(invalid_name)

    extra_field = bundle()
    extra_field["commands"] = ["python main.py"]
    with pytest.raises(WorkspaceValidationError, match="only project_name and files"):
        validate_project_bundle(extra_field)


def test_bundle_rejects_null_bytes_and_total_size_overflow():
    with pytest.raises(WorkspaceValidationError, match="null bytes"):
        validate_project_bundle(bundle([
            {"path": "main.py", "content": "print('a')\\x00"},
        ]))

    files = [
        {"path": f"large-{i}.txt", "content": "x" * 500_000}
        for i in range(17)
    ]
    with pytest.raises(WorkspaceValidationError, match="total size"):
        validate_project_bundle(bundle(files))
