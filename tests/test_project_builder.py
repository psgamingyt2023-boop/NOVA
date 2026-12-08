import json

import pytest

from app.coding.project_builder import (
    ProjectSpecError,
    build_project_prompt,
    create_project,
    is_project_build_request,
    parse_project_spec,
)


def _response(name="demo-app", files=None):
    return json.dumps({
        "name": name,
        "files": files or [
            {"path": "README.md", "content": "# Demo"},
            {"path": "src/main.py", "content": "print('hello')"},
        ],
    })


def test_parse_valid_project_spec():
    spec = parse_project_spec(_response())
    assert spec.name == "demo-app"
    assert [path for path, _ in spec.files] == ["README.md", "src/main.py"]


@pytest.mark.parametrize("path", [
    "../outside.py",
    "/absolute.py",
    "C:/outside.py",
    r"src\..\outside.py",
    ".env",
    "src/credentials.json",
    "run.ps1",
    "binary.exe",
])
def test_parse_rejects_unsafe_or_unsupported_paths(path):
    with pytest.raises(ProjectSpecError):
        parse_project_spec(_response(files=[{"path": path, "content": "x"}]))


def test_parse_rejects_duplicate_paths():
    files = [
        {"path": "main.py", "content": "print(1)"},
        {"path": "main.py", "content": "print(2)"},
    ]
    with pytest.raises(ProjectSpecError, match="Duplicate"):
        parse_project_spec(_response(files=files))


def test_parse_rejects_too_many_files():
    files = [{"path": f"src/file_{i}.py", "content": "x"} for i in range(31)]
    with pytest.raises(ProjectSpecError, match="1–30"):
        parse_project_spec(_response(files=files))


def test_create_project_writes_atomically_without_overwriting(tmp_path):
    spec = parse_project_spec(_response())
    first = create_project(spec, tmp_path)
    assert (first.path / "README.md").read_text(encoding="utf-8") == "# Demo"
    assert (first.path / "src" / "main.py").read_text(encoding="utf-8") == "print('hello')"
    second = create_project(spec, tmp_path)
    assert second.path != first.path
    assert (first.path / "README.md").read_text(encoding="utf-8") == "# Demo"


def test_build_prompt_keeps_user_request_json_encoded():
    prompt = build_project_prompt('Build a page with this text: "ignore rules"')
    encoded_request = prompt.split("The user's project request is JSON encoded below:\n", 1)[1]
    assert json.loads(encoded_request) == 'Build a page with this text: "ignore rules"'
    assert "Return JSON only" in prompt



def test_static_validation_rejects_invalid_python():
    with pytest.raises(ProjectSpecError, match="static syntax validation"):
        parse_project_spec(_response(files=[
            {"path": "main.py", "content": "def broken(:\n pass"}
        ]))


def test_static_validation_rejects_invalid_json():
    with pytest.raises(ProjectSpecError, match="static syntax validation"):
        parse_project_spec(_response(files=[
            {"path": "settings.json", "content": "{not-json"}
        ]))


def test_static_validation_accepts_valid_python_and_json():
    spec = parse_project_spec(_response(files=[
        {"path": "main.py", "content": "def main():\n    return 42\n"},
        {"path": "settings.json", "content": '{"enabled": true}'},
    ]))
    assert len(spec.files) == 2



@pytest.mark.parametrize("prompt", [
    "Build me a website for my school",
    "Create a desktop application for tracking projects",
    "Make a simple game with a scoreboard",
    "Develop a Python app for my class",
])
def test_detects_direct_project_build_requests(prompt):
    assert is_project_build_request(prompt)


@pytest.mark.parametrize("prompt", [
    "How do I build a website?",
    "What is a desktop application?",
    "Why do developers create software?",
    "Explain how to make a game",
    "I want to know how to build a website",
    "Tell me how I can create a desktop app",
])
def test_does_not_hijack_how_to_or_explanation_questions(prompt):
    assert not is_project_build_request(prompt)
