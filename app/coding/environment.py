"""Isolated dependency setup for NOVA-generated projects.

Only ordinary package requirements are accepted. VCS URLs, direct URLs, local
paths, pip options and environment markers are rejected. Installation happens
inside the project's own virtual environment and only after user approval.
"""
import subprocess
import tempfile
import threading
import time
import venv
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


class DependencyInstallError(ValueError):
    pass


def parse_project_requirements(requirements_path):
    path = Path(requirements_path)
    if path.name.casefold() != "requirements.txt" or not path.is_file() or path.is_symlink():
        raise DependencyInstallError("A normal requirements.txt file is required.")
    requirements = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("-", ".", "/", "\\", "git+", "http:", "https:")):
            raise DependencyInstallError(f"Line {number}: pip options, URLs and local paths are not allowed.")
        try:
            requirement = Requirement(line)
        except Exception as error:
            raise DependencyInstallError(f"Line {number}: invalid package requirement.") from error
        if requirement.url is not None or requirement.marker is not None:
            raise DependencyInstallError(f"Line {number}: direct URLs and environment markers are not allowed.")
        if not canonicalize_name(requirement.name):
            raise DependencyInstallError(f"Line {number}: invalid package name.")
        requirements.append(str(requirement))
        if len(requirements) > 40:
            raise DependencyInstallError("A project may request at most 40 dependencies.")
    return tuple(requirements)


def install_project_dependencies(project_path, cancel_event=None, progress=None, timeout=600):
    original_root = Path(project_path)
    if original_root.is_symlink():
        raise DependencyInstallError("Project folder cannot be a symbolic link.")
    root = original_root.resolve()
    if not root.is_dir():
        raise DependencyInstallError("Project folder is not a normal directory.")
    requirements = parse_project_requirements(root / "requirements.txt")
    if not requirements:
        return "No third-party dependencies were listed."
    cancelled = cancel_event or threading.Event()
    report = progress or (lambda message: None)
    environment = root / ".venv"
    if environment.is_symlink():
        raise DependencyInstallError("Refusing to use a symbolic-link virtual environment.")
    if not environment.exists():
        report("Creating an isolated project virtual environment...")
        venv.EnvBuilder(with_pip=True, clear=False).create(str(environment))
    python = environment / ("Scripts/python.exe" if __import__("os").name == "nt" else "bin/python")
    if not python.is_file():
        raise DependencyInstallError("The project's virtual environment is incomplete.")
    if cancelled.is_set():
        return "Dependency installation cancelled."
    report(f"Installing {len(requirements)} dependencies into .venv...")
    started = time.monotonic()
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as log:
        process = subprocess.Popen(
            [str(python), "-m", "pip", "install", "--disable-pip-version-check", *requirements],
            cwd=str(root), stdout=log, stderr=subprocess.STDOUT, text=True,
        )
        while process.poll() is None:
            if cancelled.wait(0.25):
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                return "Dependency installation cancelled."
            if time.monotonic() - started > timeout:
                process.kill()
                process.wait(timeout=5)
                raise DependencyInstallError("Dependency installation exceeded the 10-minute limit.")
        log.seek(0)
        output = log.read()
    if process.returncode != 0:
        raise DependencyInstallError(
            "pip could not install the requested packages.\n" + output[-5000:]
        )
    report("Dependencies installed successfully in the isolated .venv.")
    return f"Installed {len(requirements)} dependencies into {environment}."
