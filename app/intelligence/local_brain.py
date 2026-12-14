"""NOVA's own brain: a small instruct model, on this PC, with no key and no account.

What this is, honestly: a 1.5B or 3B parameter instruction-tuned language model,
quantised to four bits, running on the CPU through llama.cpp. It talks well enough
to hold a conversation, it answers instantly-ish on an i7 with no GPU, and it is
about a second per short sentence on this class of laptop. It is not a frontier
model and it will not reason like one. The app says that plainly, and the cloud
providers stay available for the things it is bad at - which is why coding can be
sent to a cloud model when he has a key.

Two downloads, both verified by SHA-256 before they are used:
  - llama.cpp's own Windows CPU build, about 27 MB, unpacked next to the model.
  - one GGUF model file, 1.1 GB for the fast one, 2.1 GB for the smarter one.

Nothing is fetched until he asks for it. With no model installed and no key
configured, NOVA says exactly that instead of pretending to think.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

SERVER_ZIP_URL = (
    "https://github.com/ggml-org/llama.cpp/releases/download/b13265/"
    "llama-b13265-bin-win-cpu-x64.zip"
)
SERVER_ZIP_SHA256 = "58d46465abd3ba50f500fceeabefdee5f522251c2eb517ea2fb0c16a45bde392"
SERVER_ZIP_BYTES = 27_233_898
SERVER_EXE = "llama-server.exe"
USER_AGENT = "NOVA/3.0 (Windows desktop assistant)"


@dataclass(frozen=True)
class Model:
    key: str
    label: str
    filename: str
    url: str
    sha256: str
    bytes: int
    note: str

    @property
    def gigabytes(self) -> str:
        return "%.1f GB" % (self.bytes / (1024 ** 3))


MODELS = {
    "fast": Model(
        key="fast",
        label="NOVA Fast · Qwen2.5 1.5B",
        filename="qwen2.5-1.5b-instruct-q4_k_m.gguf",
        url=("https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/"
             "qwen2.5-1.5b-instruct-q4_k_m.gguf"),
        sha256="6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e",
        bytes=1_117_320_736,
        note="answers quickly on a laptop CPU; good for conversation, weak at code",
    ),
    "smart": Model(
        key="smart",
        label="NOVA Smart · Qwen2.5 3B",
        filename="qwen2.5-3b-instruct-q4_k_m.gguf",
        url=("https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/"
             "qwen2.5-3b-instruct-q4_k_m.gguf"),
        sha256="626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d",
        bytes=2_104_932_768,
        note="better answers, about twice the download and noticeably slower on CPU",
    ),
}
DEFAULT_MODEL = "fast"


def brain_dir(base: Optional[str | Path] = None) -> Path:
    if base is not None:
        return Path(base)
    local = os.getenv("NOVA_BRAIN_DIR", "").strip()
    if local:
        return Path(local)
    try:
        from PySide6.QtCore import QStandardPaths

        root = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation)
    except Exception:                                          # noqa: BLE001
        root = str(Path.home() / ".nova")
    return Path(root) / "brain"


def model_path(model: Model, base: Optional[str | Path] = None) -> Path:
    return brain_dir(base) / model.filename


def server_path(base: Optional[str | Path] = None) -> Path:
    return brain_dir(base) / SERVER_EXE


def installed_model(base: Optional[str | Path] = None) -> Optional[Model]:
    """The model that is on disk and complete, if any."""
    for key in (DEFAULT_MODEL, "smart", "fast"):
        model = MODELS[key]
        path = model_path(model, base)
        try:
            if path.is_file() and path.stat().st_size == model.bytes:
                return model
        except OSError:
            continue
    return None


def server_installed(base: Optional[str | Path] = None) -> bool:
    return server_path(base).is_file()


def _sha256(path: Path, progress: Optional[Callable[[int, int], None]] = None) -> str:
    digest = hashlib.sha256()
    total = path.stat().st_size
    done = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    return digest.hexdigest()


def download(url: str, destination: Path, expected_sha256: str, expected_bytes: int = 0,
             progress: Optional[Callable[[int, int], None]] = None,
             timeout: int = 60) -> Path:
    """Fetch one file to a temporary name, verify it, then move it into place.

    A half-downloaded 2 GB file is never left where the app would load it, and a
    file that fails its checksum is deleted rather than used.
    """
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        total = int(response.headers.get("Content-Length") or expected_bytes or 0)
        done = 0
        with partial.open("wb") as handle:
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    if expected_bytes and partial.stat().st_size != expected_bytes:
        partial.unlink(missing_ok=True)
        raise ValueError(
            "The download stopped early (%d of %d bytes)."
            % (partial.stat().st_size if partial.exists() else 0, expected_bytes))
    actual = _sha256(partial)
    if expected_sha256 and actual.casefold() != expected_sha256.casefold():
        partial.unlink(missing_ok=True)
        raise ValueError("The download did not match its checksum, so NOVA discarded it.")
    shutil.move(str(partial), str(destination))
    return destination


def install_server(base: Optional[str | Path] = None,
                   progress: Optional[Callable[[int, int], None]] = None) -> Path:
    """Download llama.cpp's Windows build and unpack the server next to the model."""
    target = brain_dir(base)
    target.mkdir(parents=True, exist_ok=True)
    archive = target / "llama-server.zip"
    download(SERVER_ZIP_URL, archive, SERVER_ZIP_SHA256, SERVER_ZIP_BYTES, progress)
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.namelist():
            name = Path(member).name
            if not name:
                continue
            # Flat unpack: the archive keeps its own folder, and the DLLs beside
            # the exe are what make it run.
            with bundle.open(member) as source, (target / name).open("wb") as sink:
                shutil.copyfileobj(source, sink)
    archive.unlink(missing_ok=True)
    if not server_path(base).is_file():
        raise ValueError("The llama.cpp archive did not contain " + SERVER_EXE + ".")
    return server_path(base)


def install_model(key: str = DEFAULT_MODEL, base: Optional[str | Path] = None,
                  progress: Optional[Callable[[int, int], None]] = None) -> Model:
    model = MODELS[key]
    download(model.url, model_path(model, base), model.sha256, model.bytes, progress)
    return model


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class LocalBrain:
    """Starts llama-server on a loopback port and talks to it."""

    def __init__(self, model: Optional[Model] = None, base: Optional[str | Path] = None):
        self.base = base
        self.model = model or installed_model(base)
        self.process: Optional[subprocess.Popen] = None
        self.port = 0

    @property
    def available(self) -> bool:
        return bool(self.model) and server_installed(self.base)

    def start(self, timeout: float = 60.0) -> bool:
        if self.process is not None and self.process.poll() is None:
            return True
        if not self.available:
            return False
        self.port = free_port()
        command = [
            str(server_path(self.base)),
            "-m", str(model_path(self.model, self.base)),
            "--host", "127.0.0.1", "--port", str(self.port),
            "-c", "4096", "-t", str(max(2, (os.cpu_count() or 4) - 1)),
            "--no-webui", "--jinja",
        ]
        creation = 0
        if sys.platform == "win32":
            creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.process = subprocess.Popen(
            command,
            cwd=str(brain_dir(self.base)),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation,
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.process = None
                return False
            if self._healthy():
                return True
            time.sleep(0.25)
        self.stop()
        return False

    def _healthy(self) -> bool:
        try:
            request = urllib.request.Request(
                f"http://127.0.0.1:{self.port}/health",
                headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=2) as response:
                return response.status == 200
        except Exception:                                      # noqa: BLE001
            return False

    def stop(self):
        process, self.process = self.process, None
        if process is None:
            return
        try:
            process.terminate()
            process.wait(timeout=5)
        except Exception:                                      # noqa: BLE001
            try:
                process.kill()
            except Exception:                                  # noqa: BLE001
                pass

    def chat(self, prompt: str, history=None, timeout: float = 120.0,
             max_tokens: int = 512) -> str:
        """One answer from the local model. Raises when it is not running."""
        if self.process is None and not self.start():
            raise RuntimeError("The offline brain is not running.")
        messages = []
        for item in (history or [])[-8:]:
            role = item.get("role")
            text = item.get("content")
            if role in ("user", "assistant") and text:
                messages.append({"role": role, "content": str(text)[:4000]})
        messages.append({"role": "user", "content": str(prompt)})
        payload = json.dumps({
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.7,
            "top_p": 0.9,
            "stream": False,
        }).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/v1/chat/completions",
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read(4 * 1024 * 1024).decode("utf-8"))
        choices = body.get("choices") or []
        if not choices:
            raise RuntimeError("The offline brain returned nothing.")
        return str(choices[0].get("message", {}).get("content") or "").strip()


_SHARED: Optional[LocalBrain] = None


def shared_brain(base: Optional[str | Path] = None) -> LocalBrain:
    """One server for the whole app, started on first use and reused after that."""
    global _SHARED
    if _SHARED is None:
        _SHARED = LocalBrain(base=base)
    return _SHARED


def shutdown():
    global _SHARED
    if _SHARED is not None:
        _SHARED.stop()
        _SHARED = None


def status_line(base: Optional[str | Path] = None) -> str:
    """One honest line about what NOVA's own brain can do right now."""
    model = installed_model(base)
    if model is None:
        return ("No offline brain installed yet. It is a one-time download, about "
                + MODELS[DEFAULT_MODEL].gigabytes + ", and then NOVA talks with no key.")
    if not server_installed(base):
        return ("The offline model is here but its runtime is missing, so it cannot run yet.")
    return (model.label + " · runs on this CPU, no key, no account. It is a small model: "
            "good conversation, and it will not reason like a cloud one.")
