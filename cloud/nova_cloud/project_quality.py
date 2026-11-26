"""Non-executing static checks for generated NOVA project manifests.

This module parses selected text formats only. It never imports project modules,
runs scripts, resolves dependencies, starts subprocesses, or accesses a network.
"""
import ast
import json
import tomllib
from html.parser import HTMLParser


class _HTMLStructureParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = set()

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag.lower())

    def handle_startendtag(self, tag, attrs):
        self.tags.add(tag.lower())


def inspect_project_files(files: list[dict]) -> dict:
    """Run bounded parser checks on known file types; report other types as skipped."""
    checks = []
    issues = []
    skipped = []

    for item in files:
        path = item["path"]
        content = item["content"]
        lowered = path.lower()
        try:
            if lowered.endswith(".py"):
                ast.parse(content, filename=path, mode="exec")
                checks.append({"path": path, "kind": "python_syntax", "status": "passed"})
            elif lowered.endswith(".json"):
                json.loads(content)
                checks.append({"path": path, "kind": "json_syntax", "status": "passed"})
            elif lowered.endswith(".toml"):
                tomllib.loads(content)
                checks.append({"path": path, "kind": "toml_syntax", "status": "passed"})
            elif lowered.endswith((".html", ".htm")):
                parser = _HTMLStructureParser()
                parser.feed(content)
                parser.close()
                required = {"html", "head", "body"}
                missing = sorted(required - parser.tags)
                if missing:
                    raise ValueError("Missing expected document elements: " + ", ".join(missing))
                checks.append({"path": path, "kind": "html_parse", "status": "passed"})
            elif lowered.endswith(".css"):
                if content.count("{") != content.count("}"):
                    raise ValueError("CSS opening and closing brace counts do not match.")
                checks.append({"path": path, "kind": "css_brace_balance", "status": "passed"})
            else:
                skipped.append(path)
        except (SyntaxError, ValueError, TypeError) as error:
            message = str(error).splitlines()[0][:240] or "Static validation failed."
            issues.append({"path": path, "message": message})

    return {
        "passed": not issues,
        "checked_file_count": len(checks),
        "skipped_file_count": len(skipped),
        "checks": checks,
        "skipped_files": skipped,
        "issues": issues,
        "execution_enabled": False,
        "notice": "Static parsing only. No project code was executed and no dependencies were installed.",
    }
