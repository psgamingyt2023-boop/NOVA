from pathlib import Path

import pytest

from app.coding.environment import DependencyInstallError, parse_project_requirements


def test_project_requirements_accept_normal_pinned_packages(tmp_path):
    requirements = tmp_path / "requirements.txt"
    requirements.write_text("# dependencies\nrequests==2.32.3\nrich>=13.7\n", encoding="utf-8")
    assert parse_project_requirements(requirements) == ("requests==2.32.3", "rich>=13.7")


@pytest.mark.parametrize("line", [
    "--index-url https://example.invalid/simple",
    "git+https://example.invalid/repo.git",
    "requests @ https://example.invalid/requests.whl",
    "-e ../local-package",
    "requests; python_version < '3.12'",
])
def test_project_requirements_reject_remote_options_and_markers(tmp_path, line):
    requirements = tmp_path / "requirements.txt"
    requirements.write_text(line + "\n", encoding="utf-8")
    with pytest.raises(DependencyInstallError):
        parse_project_requirements(requirements)


def test_project_requirements_rejects_too_many_packages(tmp_path):
    requirements = tmp_path / "requirements.txt"
    requirements.write_text("\n".join(f"package{i}==1.0" for i in range(41)), encoding="utf-8")
    with pytest.raises(DependencyInstallError):
        parse_project_requirements(requirements)
