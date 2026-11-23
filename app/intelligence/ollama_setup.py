"""Safe, fixed-command setup worker for NOVA's local Ollama model."""
import os
import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.intelligence.providers import DEFAULT_OLLAMA_MODEL, ollama_status


def find_ollama_executable():
    found = shutil.which("ollama")
    if found:
        return found
    candidates = []
    local = os.getenv("LOCALAPPDATA")
    program_files = os.getenv("PROGRAMFILES")
    if local:
        candidates.append(Path(local) / "Programs" / "Ollama" / "ollama.exe")
    if program_files:
        candidates.append(Path(program_files) / "Ollama" / "ollama.exe")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def build_pull_command(executable):
    # Never accept model names or command fragments from chat/model output.
    return [str(executable), "pull", DEFAULT_OLLAMA_MODEL]


class OllamaModelWorker(QThread):
    output = Signal(str)
    completed = Signal()
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._process = None
        self._cancel_requested = False

    def cancel(self):
        self._cancel_requested = True
        if self._process and self._process.poll() is None:
            try:
                self._process.terminate()
            except OSError:
                pass

    def run(self):
        try:
            status = ollama_status()
            if status["model_available"]:
                self.completed.emit()
                return
            if not status["available"]:
                raise RuntimeError(
                    "Ollama is not running. Install it from the official download page, "
                    "open Ollama once, then retry this download."
                )
            executable = find_ollama_executable()
            if not executable:
                raise RuntimeError(
                    "Ollama's local service is running, but its command-line program "
                    "could not be found. Restart NOVA after installing Ollama."
                )
            self.output.emit(
                "Downloading " + DEFAULT_OLLAMA_MODEL +
                " from Ollama's model library. This is a one-time download."
            )
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._process = subprocess.Popen(
                build_pull_command(executable),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                creationflags=creationflags,
            )
            for line in iter(self._process.stdout.readline, ""):
                if self._cancel_requested:
                    break
                value = line.strip()
                if value:
                    self.output.emit(value[:500])
            code = self._process.wait(timeout=10)
            if self._cancel_requested:
                raise RuntimeError("Local model download was cancelled.")
            if code != 0:
                raise RuntimeError(
                    "Ollama model download failed with exit code " + str(code) +
                    ". Check the Ollama app and internet connection, then retry."
                )
            refreshed = ollama_status()
            if not refreshed["model_available"]:
                raise RuntimeError(
                    "Ollama finished, but NOVA could not verify the model. "
                    "Restart Ollama and check its model list."
                )
            self.completed.emit()
        except Exception as error:
            self.failed.emit(str(error))
        finally:
            if self._process and self._process.stdout:
                try:
                    self._process.stdout.close()
                except OSError:
                    pass
            self._process = None
