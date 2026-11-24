"""Deterministic starter-project templates.

This module creates small, readable starter files from a strict specification.
User-provided descriptions/features are placed in README text only; they are
never interpreted as code, shell commands, package scripts or dependencies.
No generated code is executed.
"""
import re

from nova_cloud.workspaces import WorkspaceValidationError, validate_project_bundle

SUPPORTED_LANGUAGES = {"python", "javascript", "html"}
MAX_FEATURES = 20


def _markdown_text(value: str) -> str:
    # Keep user-provided text as plain paragraph/list text, not Markdown syntax.
    return value.replace("\\", "\\\\").replace("`", "\\`").replace("<", "&lt;").replace(">", "&gt;")


def build_project_scaffold(spec: dict) -> dict:
    if not isinstance(spec, dict) or set(spec) - {"project_name", "language", "description", "features"}:
        raise WorkspaceValidationError("Scaffold specification contains unsupported fields.")
    name = spec.get("project_name")
    language = spec.get("language")
    description = spec.get("description")
    features = spec.get("features", [])

    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
        raise WorkspaceValidationError("Project name must be a simple 1–64 character identifier.")
    if not isinstance(language, str) or language.strip().lower() not in SUPPORTED_LANGUAGES:
        raise WorkspaceValidationError("Supported starter languages are python, javascript and html.")
    language = language.strip().lower()
    if not isinstance(description, str) or not description.strip() or len(description) > 3000:
        raise WorkspaceValidationError("Project description must contain 1–3000 characters.")
    if (
        not isinstance(features, list) or len(features) > MAX_FEATURES
        or any(not isinstance(item, str) or not item.strip() or len(item) > 300 for item in features)
    ):
        raise WorkspaceValidationError(f"Features must be a list of up to {MAX_FEATURES} short text items.")

    safe_description = _markdown_text(description.strip())
    feature_lines = "\\n".join(f"- {_markdown_text(item.strip())}" for item in features) or "- Add your first feature"
    readme = (
        f"# {name}\\n\\n{safe_description}\\n\\n"
        f"## Planned features\\n\\n{feature_lines}\\n\\n"
        "## Getting started\\n\\n"
        "Review the starter files before running anything. No dependencies were installed and no code was executed by NOVA.\\n"
    )

    if language == "python":
        package = name.lower().replace("-", "_")
        files = [
            {"path": "README.md", "content": readme},
            {"path": "pyproject.toml", "content": (
                "[build-system]\\nrequires = [\\"setuptools>=68\\"]\\nbuild-backend = \\"setuptools.build_meta\\"\\n\\n"
                f"[project]\\nname = \\"{name}\\"\\nversion = \\"0.1.0\\"\\nrequires-python = \\">=3.11\\"\\n"
            )},
            {"path": f"src/{package}/__init__.py", "content": '"""Application package."""\\n'},
            {"path": f"src/{package}/main.py", "content": (
                '"""Application entry point."""\\n\\n'
                'def main() -> None:\\n'
                f'    print("Welcome to {name}")\\n\\n'
                'if __name__ == "__main__":\\n'
                '    main()\\n'
            )},
            {"path": "tests/test_smoke.py", "content": (
                "from importlib.util import find_spec\\n\\n"
                f"def test_{package}_package_is_available():\\n"
                f"    assert find_spec(\\"{package}\\") is not None\\n"
            )},
        ]
    elif language == "javascript":
        files = [
            {"path": "README.md", "content": readme},
            {"path": "package.json", "content": (
                f'{{\\n  "name": "{name.lower()}",\\n  "version": "0.1.0",\\n'
                '  "private": true,\\n  "type": "module",\\n'
                '  "scripts": { "start": "node src/index.js", "test": "node --test" }\\n}\\n'
            )},
            {"path": "src/index.js", "content": (
                'export function main() {\\n'
                f'  console.log("Welcome to {name}");\\n'
                '}\\n\\n'
                'if (import.meta.url === new URL(process.argv[1], "file:").href) main();\\n'
            )},
            {"path": "test/smoke.test.js", "content": (
                'import test from "node:test";\\nimport assert from "node:assert/strict";\\n'
                'import { main } from "../src/index.js";\\n\\n'
                'test("main is available", () => { assert.equal(typeof main, "function"); });\\n'
            )},
        ]
    else:
        files = [
            {"path": "README.md", "content": readme},
            {"path": "index.html", "content": (
                "<!doctype html>\\n<html lang=\\"en\\">\\n<head>\\n"
                '  <meta charset="utf-8">\\n  <meta name="viewport" content="width=device-width, initial-scale=1">\\n'
                f'  <title>{name}</title>\\n  <link rel="stylesheet" href="styles.css">\\n'
                '</head>\\n<body>\\n  <main>\\n'
                f'    <h1>{name}</h1>\\n    <p>Your project starts here.</p>\\n'
                '  </main>\\n  <script src="app.js" defer></script>\\n</body>\\n</html>\\n'
            )},
            {"path": "styles.css", "content": (
                ":root { color-scheme: light dark; font-family: system-ui, sans-serif; }\\n"
                "body { margin: 0; min-height: 100vh; display: grid; place-items: center; }\\n"
                "main { width: min(42rem, calc(100% - 2rem)); }\\n"
            )},
            {"path": "app.js", "content": (
                'const heading = document.querySelector("h1");\\n'
                'console.info("Starter project loaded:", heading?.textContent ?? "");\\n'
            )},
        ]

    return validate_project_bundle({"project_name": name, "files": files})
