from nova_cloud.project_quality import inspect_project_files


def test_python_and_json_are_checked_without_execution():
    report = inspect_project_files([
        {"path": "src/main.py", "content": "def main():\n    return 1\n"},
        {"path": "package.json", "content": '{"private": true}'},
    ])
    assert report["passed"] is True
    assert report["checked_file_count"] == 2
    assert {item["kind"] for item in report["checks"]} == {"python_syntax", "json_syntax"}
    assert report["execution_enabled"] is False


def test_invalid_python_is_reported():
    report = inspect_project_files([{"path": "src/main.py", "content": "def broken(:\n    pass\n"}])
    assert report["passed"] is False
    assert report["issues"][0]["path"] == "src/main.py"


def test_invalid_json_and_toml_are_reported():
    report = inspect_project_files([
        {"path": "package.json", "content": '{"broken": }'},
        {"path": "pyproject.toml", "content": "[project\nname="},
    ])
    assert report["passed"] is False
    assert len(report["issues"]) == 2


def test_html_requires_basic_document_structure_and_css_braces_balance():
    good = inspect_project_files([
        {"path": "index.html", "content": "<html><head></head><body></body></html>"},
        {"path": "styles.css", "content": "body { color: red; }"},
    ])
    assert good["passed"] is True
    bad = inspect_project_files([
        {"path": "index.html", "content": "<main>missing document shell</main>"},
        {"path": "styles.css", "content": "body { color: red;"},
    ])
    assert bad["passed"] is False
    assert len(bad["issues"]) == 2


def test_unknown_file_types_are_reported_as_skipped_not_passed():
    report = inspect_project_files([{"path": "src/app.js", "content": "const x = 1;"}])
    assert report["passed"] is True
    assert report["checked_file_count"] == 0
    assert report["skipped_files"] == ["src/app.js"]


def test_static_checker_parses_but_never_executes_source():
    report = inspect_project_files([{
        "path": "src/main.py",
        "content": "raise RuntimeError('this must not execute')\n",
    }])
    assert report["passed"] is True
    assert report["execution_enabled"] is False
