"""NOVA's own brain: three sizes of one model, on this PC, with no key.

He did not want a menu, so there is none. All three sizes are installed once,
and every turn is routed to the one that suits it: a greeting to the small one,
an ordinary question to the middle one, reasoning or code to the big one. The
routing costs nothing to compute and it prints its reason, so the choice is
never a mystery.

What this is, honestly: 1.5B, 3B and 7B parameter instruction-tuned models,
quantised to four bits, running on the CPU through llama.cpp. They hold a
conversation well, the 7B is useful for real questions, and none of them is
human-level or a frontier model. The app says that in the same breath as the
good news, and a cloud key stays optional for the things they are bad at.

Downloads are verified by SHA-256 before anything uses them, and nothing is
fetched until he presses the one button.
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
from dataclasses import dataclass, field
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

# How much room the machine needs left over for Windows and the app itself before
# a model is allowed to load. A model that just barely fits will thrash or fail.
RAM_HEADROOM_GB = 2.4


@dataclass(frozen=True)
class Part:
    """One file of a model. The 7B arrives in two pieces, so this is a list."""
    filename: str
    url: str
    sha256: str
    bytes: int


@dataclass(frozen=True)
class Model:
    key: str
    label: str
    parts: tuple
    note: str
    ability: str
    working_set_gb: float

    @property
    def filename(self) -> str:
        return self.parts[0].filename

    @property
    def url(self) -> str:
        return self.parts[0].url

    @property
    def sha256(self) -> str:
        return self.parts[0].sha256

    @property
    def bytes(self) -> int:
        return sum(int(part.bytes) for part in self.parts)

    @property
    def gigabytes(self) -> str:
        return "%.1f GB" % (self.bytes / (1024 ** 3))


MODELS = {
    "fast": Model(
        key="fast",
        label="NOVA Fast · Qwen2.5 1.5B",
        parts=(Part(
            filename="qwen2.5-1.5b-instruct-q4_k_m.gguf",
            url=("https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/"
                 "qwen2.5-1.5b-instruct-q4_k_m.gguf"),
            sha256="6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e",
            bytes=1_117_320_736,
        ),),
        note="answers almost at once on a laptop CPU; good for chat, weak at code",
        ability=("Short greetings and quick questions. It is not human-level and it will "
                 "not reason through a hard problem."),
        working_set_gb=2.2,
    ),
    "smart": Model(
        key="smart",
        label="NOVA Smart · Qwen2.5 3B",
        parts=(Part(
            filename="qwen2.5-3b-instruct-q4_k_m.gguf",
            url=("https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/"
                 "qwen2.5-3b-instruct-q4_k_m.gguf"),
            sha256="626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d",
            bytes=2_104_932_768,
        ),),
        note="the everyday one: better answers, about twice the download, slower",
        ability=("Ordinary questions and conversation. Noticeably better than the 1.5B, "
                 "and still not human-level on anything that needs real reasoning."),
        working_set_gb=3.6,
    ),
    "big": Model(
        key="big",
        label="NOVA Big · Qwen2.5 7B",
        parts=(
            Part(
                filename="qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf",
                url=("https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/main/"
                     "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf"),
                sha256="dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db",
                bytes=3_993_201_344,
            ),
            Part(
                filename="qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf",
                url=("https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/main/"
                     "qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf"),
                sha256="539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a",
                bytes=689_872_288,
            ),
        ),
        note="the one that thinks; needs about 6 GB of free memory to load",
        ability=("Why-questions, comparisons, planning and code. The best of the three, "
                 "and still not human-level: it is a 7B model on a laptop CPU, so it is "
                 "slower and it can still be wrong with confidence."),
        working_set_gb=6.2,
    ),
}
MODEL_ORDER = ("fast", "smart", "big")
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


def bundled_brain_dir() -> Optional[Path]:
    """The brain that came with the installer, if this build has one.

    The setup carries the everyday model and the runtime, so NOVA answers with no key
    and nothing to configure. A model he downloaded later, in the writable folder,
    still wins: it is the one he chose.
    """
    explicit = os.getenv("NOVA_BUNDLED_BRAIN_DIR", "").strip()
    if explicit:
        return Path(explicit)
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "brain")
    here = Path(__file__).resolve()
    candidates.append(here.parents[2] / "brain")            # repo layout
    candidates.append(here.parents[2] / "installer" / "brain")
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def brain_roots(base: Optional[str | Path] = None):
    """Where a model or the runtime may be, in the order they are trusted."""
    roots = [brain_dir(base)]
    bundled = bundled_brain_dir()
    if bundled is not None and bundled not in roots:
        roots.append(bundled)
    return roots


def _find(filename: str, base: Optional[str | Path] = None) -> Optional[Path]:
    for root in brain_roots(base):
        candidate = root / filename
        if candidate.is_file():
            return candidate
    return None


def part_paths(model: Model, base: Optional[str | Path] = None):
    """Where each part is, whichever folder it is in."""
    paths = []
    for part in model.parts:
        found = _find(part.filename, base)
        paths.append(found if found is not None else brain_dir(base) / part.filename)
    return paths


def model_path(model: Model, base: Optional[str | Path] = None) -> Path:
    """The file llama.cpp is pointed at: the first part of the model."""
    return part_paths(model, base)[0]


def server_path(base: Optional[str | Path] = None) -> Path:
    found = _find(SERVER_EXE, base)
    return found if found is not None else brain_dir(base) / SERVER_EXE


def _part_is_whole(part: Part, path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size == int(part.bytes)
    except OSError:
        return False


def is_installed(model: Model, base: Optional[str | Path] = None) -> bool:
    """Whole and usable: either the bundled copy or one he downloaded."""
    for part, path in zip(model.parts, part_paths(model, base)):
        if not path.is_file():
            return False
        if path.parent == brain_dir(base) and not _part_is_whole(part, path):
            # A download is only trusted when it is exactly the size it should be.
            return False
    return True


def installed_models(base: Optional[str | Path] = None):
    return [MODELS[key] for key in MODEL_ORDER if is_installed(MODELS[key], base)]


def installed_model(base: Optional[str | Path] = None) -> Optional[Model]:
    """The model that is on disk and whole, preferring the one that is set."""
    for key in (preferred(), "smart", DEFAULT_MODEL, "big", "fast"):
        model = MODELS.get(key)
        if model is not None and is_installed(model, base):
            return model
    return None


def server_installed(base: Optional[str | Path] = None) -> bool:
    return server_path(base).is_file()


def total_download_bytes() -> int:
    return sum(MODELS[key].bytes for key in MODEL_ORDER)


def physical_cores() -> Optional[int]:
    """How many real cores this machine has, or None when it cannot be told.

    llama.cpp gets slower, not faster, when it is given more threads than there are
    physical cores: hyperthreads contend for the same execution units. On his i7 that
    is the difference between 4 workers and 7 workers doing 4 workers' worth of work.
    """
    try:
        import ctypes

        if sys.platform == "win32":
            class _Info(ctypes.Structure):
                _fields_ = [("Relationship", ctypes.c_uint),
                            ("Reserved0", ctypes.c_uint),
                            ("Reserved1", ctypes.c_ulonglong * 2),
                            ("Flags", ctypes.c_ubyte),
                            ("Reserved2", ctypes.c_ubyte * 27)]

            count = ctypes.c_ulong(0)
            kernel32 = ctypes.windll.kernel32
            # The first call fails on purpose and fills in how much room is needed.
            kernel32.GetLogicalProcessorInformation(None, ctypes.byref(count))
            entries = count.value // ctypes.sizeof(_Info)
            if entries <= 0:
                return None
            buffer = (_Info * entries)()
            if not kernel32.GetLogicalProcessorInformation(buffer, ctypes.byref(count)):
                return None
            # RelationProcessorCore == 0
            return sum(1 for entry in buffer if entry.Relationship == 0) or None
    except Exception:                                          # noqa: BLE001
        return None
    return None


def brain_threads() -> int:
    """The thread count to give the model server."""
    override = os.getenv("NOVA_BRAIN_THREADS", "").strip()
    if override.isdigit() and int(override) > 0:
        return int(override)
    logical = os.cpu_count() or 4
    real = physical_cores()
    if real:
        return max(1, min(real, logical))
    # No topology available: on a machine with enough logical processors to be
    # hyperthreaded, half of them is the honest guess.
    if logical >= 8 and logical % 2 == 0:
        return max(1, logical // 2)
    return max(1, logical)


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


class DownloadStopped(RuntimeError):
    """The person paused the download. The bytes so far are kept for next time."""


def download(url: str, destination: Path, expected_sha256: str, expected_bytes: int = 0,
             progress: Optional[Callable[[int, int], None]] = None,
             timeout: int = 60,
             should_stop: Optional[Callable[[], bool]] = None,
             resume: bool = True) -> Path:
    """Fetch one file to a temporary name, verify it, then move it into place.

    A half-downloaded file is never left where the app would load it, and a file
    that fails its checksum is deleted rather than used. An interrupted transfer
    keeps its bytes and asks the server for the rest next time, so a stopped
    download costs the pause, not the whole file.
    """
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".part")
    have = partial.stat().st_size if (resume and partial.exists()) else 0
    if expected_bytes and have > expected_bytes:
        partial.unlink(missing_ok=True)
        have = 0
    headers = {"User-Agent": USER_AGENT}
    if have:
        headers["Range"] = "bytes=%d-" % have
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        # A server that ignores Range answers 200 with the whole file, so the
        # partial bytes are thrown away rather than appended to.
        if have and getattr(response, "status", 200) != 206:
            have = 0
        total = int(response.headers.get("Content-Length") or 0) + have
        if not total:
            total = expected_bytes or 0
        done = have
        if progress:
            progress(done, total)
        mode = "ab" if have else "wb"
        with partial.open(mode) as handle:
            while True:
                if should_stop and should_stop():
                    raise DownloadStopped("The download was paused.")
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    if expected_bytes and partial.stat().st_size != expected_bytes:
        size = partial.stat().st_size
        partial.unlink(missing_ok=True)
        raise ValueError("The download stopped early (%d of %d bytes)." % (size, expected_bytes))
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
                  progress: Optional[Callable[[int, int], None]] = None,
                  should_stop: Optional[Callable[[], bool]] = None) -> Model:
    model = MODELS[key]
    for part, path in zip(model.parts, part_paths(model, base)):
        if _part_is_whole(part, path):
            continue
        download(part.url, path, part.sha256, part.bytes, progress,
                 should_stop=should_stop)
    return model


def install_all(base: Optional[str | Path] = None,
                progress: Optional[Callable[[int, int], None]] = None,
                current: Optional[Callable[[str], None]] = None,
                should_stop: Optional[Callable[[], bool]] = None):
    """Every size, once. The app decides which one answers, not him."""
    installed = []
    for key in MODEL_ORDER:
        if current:
            current(key)
        installed.append(install_model(key, base, progress, should_stop=should_stop))
    return installed


# -- how much memory is actually free ---------------------------------------
def available_ram_gb() -> Optional[float]:
    """Free memory in GB, from the OS. None when it cannot be read."""
    try:
        import psutil

        return psutil.virtual_memory().available / (1024 ** 3)
    except Exception:                                          # noqa: BLE001
        pass
    if sys.platform == "win32":
        try:
            import ctypes

            class _Status(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _Status()
            status.dwLength = ctypes.sizeof(_Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return status.ullAvailPhys / (1024 ** 3)
        except Exception:                                      # noqa: BLE001
            return None
        return None
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / (1024 ** 2)
    except Exception:                                          # noqa: BLE001
        return None
    return None


def fits(model: Model, ram_gb: Optional[float] = None) -> bool:
    free = available_ram_gb() if ram_gb is None else float(ram_gb)
    if free is None:
        return True                       # cannot tell, so do not block the attempt
    return float(model.working_set_gb) + RAM_HEADROOM_GB <= free


def pick_model(tier: str, base: Optional[str | Path] = None,
               ram_gb: Optional[float] = None):
    """The model for a tier, and a plain reason when it has to be a smaller one."""
    want = MODELS.get(tier) or MODELS[DEFAULT_MODEL]
    on_disk = installed_models(base)
    if want in on_disk and fits(want, ram_gb):
        return want, ""
    if want in on_disk:
        for key in ("smart", "fast"):
            smaller = MODELS[key]
            if smaller in on_disk and fits(smaller, ram_gb):
                return smaller, (
                    "The %s needs about %.1f GB of free memory and this PC does not have "
                    "that free right now, so I am using the %s instead."
                    % (want.label.split("·")[-1].strip(), want.working_set_gb, smaller.label))
        return want, ""
    for key in (tier, DEFAULT_MODEL, "smart", "fast", "big"):
        model = MODELS.get(key)
        if model is not None and model in on_disk:
            return model, ""
    return None, ""


# -- measured speed, kept between runs --------------------------------------
def speeds_path(base: Optional[str | Path] = None) -> Path:
    return brain_dir(base) / "speeds.json"


def load_speeds(base: Optional[str | Path] = None) -> dict:
    try:
        return json.loads(speeds_path(base).read_text(encoding="utf-8")) or {}
    except Exception:                                          # noqa: BLE001
        return {}


def save_speed(key: str, tokens_per_second: float,
               base: Optional[str | Path] = None) -> None:
    data = load_speeds(base)
    data[str(key)] = {
        "tokens_per_second": round(float(tokens_per_second), 1),
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    try:
        speeds_path(base).parent.mkdir(parents=True, exist_ok=True)
        speeds_path(base).write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:                                          # noqa: BLE001
        pass


def measure_speed(brain: "LocalBrain", prompt: str = "In two sentences, what is a kilowatt?",
                  timeout: float = 180.0) -> float:
    """Time one short answer and report tokens per second.

    The count is an estimate from the words that came back (about 1.3 tokens a
    word for English), because llama.cpp's own counters are not exposed through
    the chat endpoint. It is labelled as an estimate where it is shown.
    """
    if brain.process is None and not brain.start(timeout=180):
        return 0.0
    started = time.monotonic()
    text = brain.chat(prompt, history=None, timeout=timeout, max_tokens=64)
    elapsed = max(0.05, time.monotonic() - started)
    words = len(str(text).split())
    if words == 0:
        return 0.0
    return (words * 1.3) / elapsed


# -- which model he last chose (kept for the settings line) ------------------
_PREFERRED: str = ""


def set_preferred(key: str) -> None:
    global _PREFERRED
    _PREFERRED = str(key or "") if str(key or "") in MODELS else ""


def preferred() -> str:
    return _PREFERRED


# -- what the last turn looked like, for the router --------------------------
_TURN_SIGNALS = {"retrieved": False, "corrected": False}
_LAST_ROUTE = {"line": ""}


def set_turn_signals(retrieved: bool = False, corrected: bool = False) -> None:
    _TURN_SIGNALS["retrieved"] = bool(retrieved)
    _TURN_SIGNALS["corrected"] = bool(corrected)


def last_route_line() -> str:
    return _LAST_ROUTE.get("line", "")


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
        self.draft_model: Optional[Model] = None

    @property
    def available(self) -> bool:
        return bool(self.model) and server_installed(self.base)

    def start(self, timeout: float = 60.0,
              draft_model: Optional[Model] = None) -> bool:
        if self.process is not None and self.process.poll() is None:
            return True
        if not self.available:
            return False
        self.draft_model = draft_model
        self.port = free_port()
        command = [
            str(server_path(self.base)),
            "-m", str(model_path(self.model, self.base)),
            "--host", "127.0.0.1", "--port", str(self.port),
            "-c", "4096", "-t", str(brain_threads()),
            "--no-webui", "--jinja",
        ]
        if draft_model is not None:
            # Speculative decoding: the small model drafts a few tokens ahead and
            # the big one checks them, which is faster than the big one alone when
            # there is memory for both.
            command += ["-md", str(model_path(draft_model, self.base)), "--draft-max", "8"]
        creation = 0
        if sys.platform == "win32":
            creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.process = subprocess.Popen(
            command,
            cwd=str(server_path(self.base).parent),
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
            except Exception:                              # noqa: BLE001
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

    def chat_stream(self, prompt: str, history=None, timeout: float = 120.0,
                    max_tokens: int = 512, on_delta=None) -> str:
        """The same answer, a piece at a time.

        A 3B model on a laptop CPU takes seconds to finish a sentence. Waiting for the
        last token to show the first one is most of what "it takes too long to respond"
        means, so the words go to the screen as they are produced. If the server
        ignores the stream flag and answers in one piece, that answer is used as it is.
        """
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
            "stream": True,
        }).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/v1/chat/completions",
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            method="POST",
        )
        pieces = []
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content_type = str(response.headers.get("Content-Type") or "")
            if "event-stream" not in content_type:
                body = json.loads(response.read(4 * 1024 * 1024).decode("utf-8"))
                choices = body.get("choices") or []
                if not choices:
                    raise RuntimeError("The offline brain returned nothing.")
                text = str(choices[0].get("message", {}).get("content") or "").strip()
                if text and on_delta:
                    on_delta(text)
                return text
            for raw in response:
                line = raw.decode("utf-8", "replace").strip()
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except ValueError:
                    continue
                choices = event.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                piece = delta.get("content")
                if piece:
                    pieces.append(piece)
                    if on_delta:
                        on_delta(piece)
        return "".join(pieces).strip()


@dataclass
class Answer:
    """One answer, with which model gave it and how it was produced."""
    text: str
    tier: str = DEFAULT_MODEL
    model: Optional[Model] = None
    speculative: bool = False
    note: str = ""

    @property
    def label(self) -> str:
        return (self.model.label if self.model is not None else "NOVA Local")


class BrainPool:
    """Keeps at most what the machine can hold, and never leaves one loaded too many."""

    def __init__(self, base: Optional[str | Path] = None):
        self.base = base
        self.servers: dict = {}

    def _server_for(self, model: Model, draft: Optional[Model] = None) -> LocalBrain:
        server = self.servers.get(model.key)
        if server is None:
            server = LocalBrain(model=model, base=self.base)
            self.servers[model.key] = server
        if server.process is None or getattr(server.process, "poll", lambda: 1)() is not None:
            server.start(draft_model=draft)
        return server

    def _unload_except(self, keep: str) -> None:
        for key, server in list(self.servers.items()):
            if key != keep:
                try:
                    server.stop()
                except Exception:                          # noqa: BLE001
                    pass

    def answer(self, prompt: str, history=None, tier: Optional[str] = None,
               on_delta=None) -> Answer:
        if not installed_models(self.base):
            raise RuntimeError("No offline model is installed yet.")
        from app.intelligence.router import describe, route

        decision = route(
            prompt,
            retrieved=_TURN_SIGNALS["retrieved"],
            corrected=_TURN_SIGNALS["corrected"],
            installed=[model.key for model in installed_models(self.base)],
        )
        if tier:
            # Some work must not be routed down: planning a task is one example.
            from app.intelligence.router import Route

            decision = Route(tier=tier, reason=decision.reason)
        model, note = pick_model(decision.tier, self.base)
        if model is None:
            raise RuntimeError("No offline model is installed yet.")

        draft = None
        if model.key == "big":
            small = MODELS["fast"]
            if small in installed_models(self.base):
                free = available_ram_gb()
                headroom = (free is None
                            or float(model.working_set_gb) + float(small.working_set_gb)
                            + RAM_HEADROOM_GB <= free)
                if headroom:
                    draft = small
        self._unload_except(model.key)
        server = self._server_for(model, draft)
        try:
            text = server.chat_stream(prompt, history=history, on_delta=on_delta)
        except Exception:                                  # noqa: BLE001
            # The big one may have been refused by the OS for memory. Say so and
            # answer with the next size down rather than failing the turn.
            if model.key == "big":
                for key in ("smart", "fast"):
                    smaller = MODELS[key]
                    if smaller in installed_models(self.base):
                        self._unload_except(key)
                        text = self._server_for(smaller).chat_stream(
                            prompt, history=history, on_delta=on_delta)
                        note = ("The %s would not load on this machine, so I answered with "
                                "the %s instead." % (model.label, smaller.label))
                        model, draft = smaller, None
                        break
                else:
                    raise
            else:
                raise
        speculative = bool(draft is not None and getattr(server, "draft", None) is not None)
        _LAST_ROUTE["line"] = describe(decision)
        return Answer(text=text, tier=model.key, model=model,
                      speculative=speculative, note=note)


_POOL: Optional[BrainPool] = None


def pool() -> BrainPool:
    global _POOL
    if _POOL is None:
        _POOL = BrainPool()
    return _POOL


def answer(prompt: str, history=None, tier: Optional[str] = None,
           on_delta=None) -> Answer:
    return pool().answer(prompt, history=history, tier=tier, on_delta=on_delta)


_SHARED: Optional[LocalBrain] = None


def shared_brain(base: Optional[str | Path] = None) -> LocalBrain:
    """One server for the whole app, started on first use and reused after that."""
    global _SHARED
    if _SHARED is None:
        _SHARED = LocalBrain(base=base)
    return _SHARED


def shutdown():
    global _SHARED, _POOL
    if _SHARED is not None:
        _SHARED.stop()
        _SHARED = None
    if _POOL is not None:
        for server in list(_POOL.servers.values()):
            try:
                server.stop()
            except Exception:                              # noqa: BLE001
                pass
        _POOL.servers.clear()


def status_line(base: Optional[str | Path] = None, preferred: str = "") -> str:
    """One honest line about what NOVA's own brain can do right now."""
    on_disk = installed_models(base)
    if not on_disk:
        return ("No offline brain installed yet. It is a one-time download, about "
                + "%.1f GB for all three sizes, and then NOVA talks with no key."
                % (total_download_bytes() / (1024 ** 3)))
    if not server_installed(base):
        return ("The offline model is here but its runtime is missing, so it cannot run yet.")
    names = ", ".join(model.label.split("·")[-1].strip() for model in on_disk)
    return ("Installed: " + names + ". NOVA picks the right size for each question on "
            "this PC, no key and no account. These are small models, not human-level: "
            "good conversation, honest limits, and a cloud key stays optional for the "
            "hard things.")
