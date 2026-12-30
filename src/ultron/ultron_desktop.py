# NOVA: changed from Open Ultron by Poorav Solanki, 26 December 2026, and
# changed again on 27 December 2026: it now runs packaged, without Python and
# without a console window (FROZEN below), and it says NOVA everywhere he can
# see it. The upstream notice and licence are in NOTICE and LICENSE.
"""NOVA desktop app: a tray icon that keeps NOVA running in the background
and always listening for "Nova".

Run:  .venv\\Scripts\\pythonw.exe -m ultron.ultron_desktop   (Windows)
      .venv/bin/python -m ultron.ultron_desktop            (Linux)
(the tray menu can also make it start at login).

Privacy by design:
- Microphone audio never leaves this PC. The wake word (openWakeWord) and
  speech-to-text (faster-whisper) both run locally. Only the sentence you say
  after "Nova" is sent, as text, to the NOVA server on 127.0.0.1.
- After a reply NOVA listens for a follow-up for a few seconds only, so
  nearby conversation isn't transcribed and sent to the cloud.
- "Private voice" in the tray speaks with the offline Windows voice (espeak-ng on
  Linux), so reply text isn't sent to Microsoft's online neural voice either.
- The mic pauses while the HUD page is listening (no double answers), and
  "Listening" in the tray turns it off completely.
"""

from __future__ import annotations

import collections
import ctypes
import json
import logging
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

import httpx
import numpy as np

from ultron import first_run, voice_id
from ultron.listening import ConversationWindow, EndOfSpeech
from ultron.core.paths import get_config_dir

ROOT = Path(__file__).resolve().parents[2]
HOME_DIR = get_config_dir()

# NOVA: what the window asked to be called, read from the file both processes share.
# It is a value, not a guess: --print-honorific prints exactly what the prompts use.
def _read_honorific() -> str:
    try:
        from ultron.first_run import read_honorific
        return read_honorific()
    except Exception:
        return "sir"


HONORIFIC = _read_honorific()
# NOVA: a packaged app has no checkout to run commands from; its working
# directory is its own data folder, which always exists.
WORK_DIR = HOME_DIR
KEYS = HOME_DIR / "cloud-keys.env"
SETTINGS = HOME_DIR / "desktop.json"
API = "http://127.0.0.1:8000"
HUD_PORT = 5173  # ensure_services moves API/HUD to free ports if other apps hold these
HUD = "http://localhost:5173/ultron"  # vite binds IPv6 localhost; 127.0.0.1 gives a network error
SR = 16000
CHUNK = 1280  # 80 ms, openWakeWord's frame size
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
IS_WIN = sys.platform == "win32"
# NOVA: True in the packaged app (PyInstaller). Nothing may assume a checkout:
# there is no .venv, no node, and sys.executable is this app, not Python.
FROZEN = bool(getattr(sys, "frozen", False))
AUTOSTART = (
    Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    / "autostart"
    / "ultron.desktop"
)  # Linux: the freedesktop login-autostart entry

log = logging.getLogger("ultron.desktop")

_DEFAULTS = {
    "listening": True,
    "ollama_autostart": False,
    "private_voice": False,
    "mic": "",
    "voice": "",  # "" = NOVA voice
    "wake_threshold": 0.5,
    "follow_up_s": 8,
    "pause_s": 1.6,
    # NOVA: hold this key to talk, release to be answered. Right Alt cannot collide
    # with Alt+Tab or Alt+F4, which is why it is the default.
    "ptt_key": "right alt",
}

# NOVA: the keys he can bind push-to-talk to, and the Windows key code for each.
# The Fn key is deliberately absent: Windows never sees it (the keyboard's own
# controller turns it into other keys), so no software can bind it.
PTT_KEYS = {
    "right alt": 0xA5,
    "right ctrl": 0xA3,
    "right shift": 0xA1,
    "f8": 0x77,
    "f9": 0x78,
    "scroll lock": 0x91,
}
_HALLUCINATION = re.compile(
    r"^\W*(thank you|thanks for watching|you|bye|\.+|okay)\W*$", re.I
)
_STOP = re.compile(
    r"^\W*(stop|wait|enough|quiet|shut up|cancel|ruko|bas|chup)\b\W*$", re.I
)
# NOVA: the wake word is NOVA's, and "NOVA" still answers because he is used to
# saying it. Speech-to-text spellings of both, because a misheard wake word is a
# silent assistant.
_ULTRON = (r"(nova|novas|no va|know va|noba|nover|nava|novah|novaa"
           r"|ultron|ultrons|iron ?tron|iron throne|ultran|ultrin|altron|alltron"
           r"|all tron|ul tron|ultra on|ultraon|old ron|ultrón)")
_WAKE_PREFIX = re.compile(r"^\W*(hey|hi|he|okay|ok)?\W*" + _ULTRON + r"\b\W*", re.I)
_WAKE_ANY = re.compile(
    r"\b" + _ULTRON + r"\b", re.I
)  # detection: "NOVA" anywhere in the burst
_STT_HINTS = "Nova, Ultron, bug bounty, recon, scope, findings, Telegram, Gmail, calendar, reminder, YouTube, Chrome."
_VIRTUAL = re.compile(
    r"virtual|oculus|vad|stereo mix|sound mapper|hands-free|cable|voicemeeter", re.I
)


# -- settings / environment --------------------------------------------------------


def load_settings() -> dict:
    try:
        s = {**_DEFAULTS, **json.loads(SETTINGS.read_text(encoding="utf-8"))}
        if s["voice"] == "en-GB-RyanNeural":  # the old voice -> NOVA's own
            s["voice"] = ""
        return s
    except (OSError, ValueError):
        return dict(_DEFAULTS)


def save_settings(s: dict) -> None:
    SETTINGS.write_text(json.dumps(s, indent=1), encoding="utf-8")


def load_env() -> None:
    """Same environment as 'Start NOVA.cmd' (keys stay in memory, never logged)."""
    for k, v in {
        "OMNIROUTE_SERVER_HOST": "127.0.0.1",
        "ULTRON_NUM_CTX": "8192",
        "ULTRON_NUM_GPU": "999",
        "UV_NO_SYNC": "1",
    }.items():
        os.environ.setdefault(k, v)
    os.environ["PATH"] += os.pathsep + r"C:\Program Files\eSpeak NG"
    try:
        for line in KEYS.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ[k.strip()] = v.strip()
    except OSError:
        log.warning("No key file at %s", KEYS)


def _port_open(port: int) -> bool:
    # "localhost" resolves to both ::1 and 127.0.0.1, so this sees a server
    # bound to either family. Vite (the HUD) binds IPv6 localhost only, so a
    # 127.0.0.1-only check would wrongly report it down and open a dead URL.
    try:
        socket.create_connection(("localhost", port), 0.5).close()
        return True
    except OSError:
        return False


_CHILDREN: list[subprocess.Popen] = []


def _is_ultron(port: int) -> bool:
    try:
        return (
            "available"
            in httpx.get(f"http://127.0.0.1:{port}/v1/speech/health", timeout=2).json()
        )
    except (httpx.HTTPError, ValueError, TypeError):
        return False


def _is_nova(port: int) -> bool:
    """Whether the server on this port is NOVA (not his old Ultron install)."""
    try:
        d = httpx.get(f"http://127.0.0.1:{port}/v1/version", timeout=2).json()
        return isinstance(d, dict) and str(d.get("product", "")) == "NOVA"
    except (httpx.HTTPError, ValueError, TypeError):
        return False


def _is_hud(port: int) -> bool:
    try:
        return (
            "<title>NOVA</title>"
            in httpx.get(f"http://localhost:{port}/", timeout=2).text
        )
    except httpx.HTTPError:
        return False


def _pick_port(first: int, ours, env: str) -> int:
    """`first`, unless another app already holds it: then the next free port. `env` pins it."""
    if os.environ.get(env, "").isdigit():
        return int(os.environ[env])
    for port in range(first, first + 10):
        if not _port_open(port) or ours(port):
            return port
    return first


def _api_port() -> int:
    return _pick_port(8000, _is_ultron, "ULTRON_API_PORT")


def _uses_local_omniroute() -> bool:
    """False when OMNIROUTE_URL points elsewhere or ULTRON_PROVIDER skips OmniRoute."""
    if os.environ.get("ULTRON_PROVIDER"):
        return False
    url = urlparse(os.environ.get("OMNIROUTE_URL", "http://127.0.0.1:20128"))
    return url.hostname in ("127.0.0.1", "localhost", "::1") and url.port == 20128


def _stt_language() -> str:
    return os.environ.get("ULTRON_STT_LANGUAGE", "").strip().lower() or "en"


def _omniroute_cmd() -> str | None:
    """OmniRoute's launcher (npm's global install), or None when it isn't installed."""
    appdata = os.environ.get("APPDATA")
    if appdata and (npm := Path(appdata) / "npm" / "omniroute.cmd").exists():
        return str(npm)
    return shutil.which("omniroute")


_LOOPBACK = ("127.0.0.1", "localhost", "::1", "0.0.0.0")


def _ollama_cmd() -> str | None:
    """Ollama's launcher: on PATH, or in the folder its installer picks by default —
    that installer does not always add PATH, and a switch that silently does nothing
    because of that is worse than no switch."""
    if found := shutil.which("ollama"):
        return found
    local = os.environ.get("LOCALAPPDATA")
    if local:
        exe = Path(local) / "Programs" / "Ollama" / "ollama.exe"
        if exe.exists():
            return str(exe)
    return None


def _is_local_ollama(url: str) -> bool:
    """An Ollama on this PC, which is the only one this program can start."""
    return urlparse(url).hostname in _LOOPBACK


def _ollama_answers(url: str) -> bool:
    try:
        return httpx.get(f"{url}/api/tags", timeout=1.5).is_success
    except httpx.HTTPError:
        return False


def ensure_ollama(url: str, enabled: bool, out) -> str | None:  # noqa: ANN001
    """Start Ollama for the local model, when the user asked for it. Returns a plain
    problem for the tray, or None.

    Off unless desktop.json says so: NOVA starting a service nobody asked for is
    indistinguishable from a fault. It is already on for most Windows installs —
    Ollama's own installer adds itself to the Run key — so this matters for the PCs
    where it was turned off, or installed from a zip."""
    if not enabled or _ollama_answers(url):
        return None
    if not _is_local_ollama(url):
        log.info("Ollama is at %s, another machine: not starting it here", url)
        return None
    cmd = _ollama_cmd()
    if cmd is None:
        log.warning("Ollama isn't installed, so the local model can't be started")
        return (
            "Ollama isn't installed: the local model needs https://ollama.com/download"
        )
    log.info("Starting Ollama")
    if _spawn("Ollama", [cmd, "serve"], out, Path.home()) is None:
        return "Ollama didn't start: the local model stays off until it does"
    return None


def _spawn_self(flag: str) -> None:
    """Run this app again with one flag, in its own process: Tk windows must be
    created on the main thread, and the tray's callbacks are not it."""
    cmd = (
        [sys.executable, flag]
        if FROZEN
        else [sys.executable, "-m", "ultron.ultron_desktop", flag]
    )
    try:
        subprocess.Popen(cmd, creationflags=NOWIN)  # nosemgrep
    except OSError:
        log.exception("Could not start NOVA with %s", flag)


def learn_voice() -> None:
    """Read three lines out loud; keep a voiceprint on this PC.

    NOVA: the voiceprint machinery already existed (voice_id) but there was no way
    for him to teach it. This is that way: three prompts, three short recordings,
    averaged into one voiceprint that never leaves the machine.
    """
    import tkinter as tk
    from tkinter import ttk

    import sounddevice as sd

    from ultron import voice_id

    root = tk.Tk()
    root.title("Teach NOVA your voice")
    root.geometry("560x300")
    root.resizable(False, False)
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    status = ttk.Label(
        root,
        text="Read each line out loud when you press Record. Three short clips are "
        "enough, and they stay on this PC - NOVA keeps a fingerprint of your voice, "
        "not a recording.",
        wraplength=520,
        justify="left",
        padding=14,
    )
    status.pack(anchor="w")
    line = ttk.Label(root, text=voice_id.LINES[0], wraplength=520, padding=(14, 6))
    line.pack(anchor="w")
    clips: list = []
    index = [0]

    def record() -> None:
        try:
            status.configure(text="Listening… read the line now.")
            root.update_idletasks()
            audio = sd.rec(int(4.0 * voice_id.SR), samplerate=voice_id.SR, channels=1, dtype="float32")
            sd.wait()
        except Exception as exc:  # noqa: BLE001 - say it in the window
            status.configure(text=f"The microphone did not work: {exc}")
            return
        clips.append(audio[:, 0].copy())
        index[0] += 1
        if index[0] < len(voice_id.LINES):
            line.configure(text=voice_id.LINES[index[0]])
            status.configure(text=f"Got {index[0]} of {len(voice_id.LINES)}. Press Record again.")
            return
        status.configure(text="Building your voiceprint…")
        root.update_idletasks()
        try:
            if not voice_id.ensure_model():
                status.configure(text="The voice model could not be downloaded. Check the connection and try again.")
                return
            voice_id.enroll(clips)
            voice_id.set_enabled(True)
        except Exception as exc:  # noqa: BLE001
            status.configure(text=f"Could not save the voiceprint: {exc}")
            return
        status.configure(text="Learned. NOVA will answer you and ignore other voices.")
        line.configure(text="You can switch this off or forget it any time from the tray.")

    ttk.Button(root, text="Record", command=record).pack(pady=6)
    ttk.Button(root, text="Close", command=root.destroy).pack()
    root.mainloop()


def _ask_key_elsewhere() -> None:
    """Open the key window in its own process: Tk must run on the main thread, and
    the tray's thread is not it."""
    cmd = (
        [sys.executable, "--ask-key"]
        if FROZEN
        else [sys.executable, "-m", "ultron.ultron_desktop", "--ask-key"]
    )
    try:
        subprocess.Popen(cmd, creationflags=NOWIN)  # nosemgrep
    except OSError:
        log.exception("Could not open the key window")


def _ultron_cmd() -> list[str]:
    """Runs NOVA's server: never ultron.exe, which Smart App Control blocks (#46).
    Windows keeps its fixed venv path; elsewhere the running interpreter is the venv's.

    NOVA: packaged, the server is the frozen copy installed beside this app
    (nova-server.exe). There is no .venv and no Python on his machine to run it
    with, so this is the branch that decides whether the installed app works."""
    if FROZEN:
        name = "nova-server.exe" if IS_WIN else "nova-server"
        here = Path(sys.executable).resolve().parent
        for candidate in (
            here / name,  # installed beside the app
            here.parent / "backend" / name,  # NOVA's own layout: desktop/ and backend/
            here / "backend" / name,
        ):
            if candidate.is_file():
                return [str(candidate)]
        log.error("The server that belongs with this app is missing (looked for %s)", name)
    exe = str(ROOT / ".venv" / "Scripts" / "python.exe") if IS_WIN else sys.executable
    return [exe, "-m", "ultron.cli"]


def _self_start_cmd() -> str:
    """The command that starts this app, for the start-at-login entry."""
    if FROZEN:
        return f'"{sys.executable}"'
    exe = ROOT / ".venv" / "Scripts" / "pythonw.exe" if IS_WIN else Path(sys.executable)
    return f'"{exe}" -m ultron.ultron_desktop'


def _spawn(what: str, cmd: list[str], out, cwd: Path) -> subprocess.Popen | None:  # noqa: ANN001
    """Start a hidden background service. A failure is logged and returns None: one
    service that can't start must not stop the others (or the tray) from coming up."""
    try:
        proc = subprocess.Popen(
            cmd,  # nosemgrep
            cwd=cwd,
            stdout=out,
            stderr=out,
            creationflags=NOWIN,
        )
    except OSError as e:
        log.error("Could not start %s (%s): %s", what, cmd[0], e)
        return None
    _CHILDREN.append(proc)
    return proc


def ensure_services() -> list[str]:
    """Start OmniRoute and the NOVA server (hidden) unless already running.

    Never raises for a service that can't start. Each one is logged and returned as a
    short, plain problem, so the app still comes up (on the local model if need be)
    and can say what is wrong."""
    global API, HUD, HUD_PORT
    problems: list[str] = []
    out = open(HOME_DIR / "desktop-services.log", "ab")  # noqa: SIM115 -- lives as long as the children
    want_omni = _uses_local_omniroute() and not _port_open(20128)
    if want_omni:
        omni = _omniroute_cmd()
        if omni is None:
            log.warning(
                "OmniRoute isn't installed and no ULTRON_PROVIDER is set, so NOVA "
                "answers from the local model only. Run 'Start NOVA.cmd --setup' "
                "to pick a cloud provider, or install OmniRoute "
                "(npm install -g omniroute)."
            )
            problems.append("No cloud brain set up: answering from the local model")
            want_omni = False
        else:
            log.info("Starting OmniRoute")
            if _spawn("OmniRoute", [omni, "--no-open"], out, Path.home()) is None:
                problems.append(
                    "OmniRoute didn't start: answering from the local model"
                )
                want_omni = False
    # Before the server, so the first reply already has a model to fall back to.
    problem = ensure_ollama(
        first_run.ollama_url(), bool(load_settings().get("ollama_autostart")), out
    )
    if problem:
        problems.append(problem)
    port = _api_port()
    API = f"http://127.0.0.1:{port}"
    HUD_PORT = _pick_port(5173, _is_hud, "ULTRON_HUD_PORT")
    HUD = f"http://localhost:{HUD_PORT}/ultron"
    if (port, HUD_PORT) != (8000, 5173):
        log.info(
            "Default ports are used by another app; NOVA uses API %d, HUD %d",
            port,
            HUD_PORT,
        )
    # The server runs straight from NOVA's own Python: `ultron gui` would start it
    # through `uv`, which isn't installed everywhere ("uv is required"), so the HUD
    # alone goes through `ultron gui --no-server`.
    if _port_open(port) and not _is_nova(port):
        # Something else answers there - his old Ultron install is the likely one. Using
        # it would serve an old page and an old brain, which looks exactly like "the
        # update changed nothing".
        log.warning("Port %d answers, but not as NOVA; using another port", port)
        port = _pick_port(port + 1, _is_ultron, "ULTRON_API_PORT")
        API = f"http://127.0.0.1:{port}"

    server = None
    if not _port_open(port):
        # NOVA: a server that dies within a second or two is usually a port that was
        # taken between the check and the bind (a leftover server from an earlier run,
        # his old install still holding 8000). Try again on another port before
        # calling it a failure, and keep every attempt in the log.
        for attempt in range(3):
            log.info("Starting the NOVA server on port %d (attempt %d)", port, attempt + 1)
            server = _spawn(
                "the NOVA server",
                [*_ultron_cmd(), "serve", "--port", str(port)],
                out,
                WORK_DIR if FROZEN else ROOT,
            )
            if server is None:
                break
            for _ in range(8):  # up to eight seconds to either answer or die
                if server.poll() is not None:
                    break
                if _port_open(port):
                    break
                time.sleep(1)
            if server.poll() is None:
                break
            tail = _services_tail()
            log.error(
                "The NOVA server exited %s on port %d. Last lines:\n%s",
                server.returncode,
                port,
                tail,
            )
            if "already running" in tail or "already registered" in tail:
                if _is_nova(port):
                    # A real NOVA server is answering: use it rather than fight it.
                    log.warning("Using the NOVA server already running on port %d", port)
                    server = None
                    return problems
                log.warning(
                    "A stale server registration (PID %s) blocked startup; clearing it "
                    "and starting again",
                    _recorded_pid() or "unknown",
                )
                _clear_registration()
                continue  # same port, clean record
            port = _pick_port(port + 1, _is_ultron, "ULTRON_API_PORT")
            API = f"http://127.0.0.1:{port}"
        if server is None:
            problems.append("The NOVA server didn't start")
            return problems
        if server.poll() is not None:
            # Three attempts, three deaths: this is not a port problem. A half-replaced
            # install (an update that ran while NOVA was still up) looks exactly like
            # this, and the cure is the installer, so say that rather than "it didn't start".
            problems.append(
                "NOVA's server will not start (exit code "
                f"{server.returncode}). The files may be half-replaced: run the NOVA "
                "installer again, or read server-crash.log in .openjarvis"
            )
            return problems
    # NOVA: packaged, there is no vite and no node to start one with. The server
    # itself serves the built page, and open_hud() points the window at it.
    if not FROZEN and not _is_hud(HUD_PORT):
        log.info("Starting NOVA HUD")
        hud_cmd = [*_ultron_cmd(), "gui", "--no-browser", "--no-server"]
        hud_cmd += ["--api-port", str(port)]
        hud_cmd += ["--frontend-port", str(HUD_PORT)]
        if _spawn("the NOVA HUD", hud_cmd, out, ROOT) is None:
            problems.append("The NOVA window (HUD) didn't start")
    for _ in range(180):
        if server is not None and server.poll() is not None:
            tail = _services_tail()
            log.error(
                "The NOVA server stopped while starting (exit code %s). Last lines:\n%s",
                server.returncode,
                tail,
            )
            problems.append(
                "The NOVA server stopped while starting (exit code "
                f"{server.returncode}). {tail.splitlines()[-1] if tail else 'See desktop-services.log'}"
            )
            return problems
        if (not want_omni or _port_open(20128)) and _port_open(port):
            return problems
        time.sleep(1)
    log.warning("Services did not come up in time")
    if not _port_open(port):
        problems.append("The NOVA server didn't come up within 3 minutes")
    else:
        problems.append("OmniRoute didn't come up within 3 minutes")
    return problems


def _recorded_pid() -> str:
    """The PID in .openjarvis/server.pid, or "" when there is none."""
    try:
        return (HOME_DIR / "server.pid").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _clear_registration() -> None:
    """Delete a server registration that names no live NOVA.

    NOVA: a server killed with taskkill never runs its cleanup, so the record keeps a
    PID that Windows hands to the next process that starts. The guard then refuses to
    start at all ("Another server is already registered (PID 1648)"), which is a dead
    end for him and nothing to do with anything that is actually running.
    """
    for name in ("server.pid", "server.json", "server.pid.identity.json"):
        try:
            (HOME_DIR / name).unlink(missing_ok=True)
        except OSError:
            log.warning("Could not remove %s", HOME_DIR / name, exc_info=True)


def _services_tail(lines: int = 12) -> str:
    """The end of desktop-services.log: what the server said before it stopped."""
    try:
        text = (HOME_DIR / "desktop-services.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.strip().splitlines()[-lines:])


def write_environment_page(problems: list[str] | None = None, port: int | None = None) -> Path:
    """Write what NOVA knows about this PC to a plain page, and return its path.

    NOVA: this exists for the one failure where he sees nothing at all - the
    backend never comes up, so there is no Settings page to open and no panel to
    read. No scripts and no assets: it has to render on a machine where nothing
    else did.
    """
    from html import escape

    from ultron import diagnostics

    if port is None:
        try:
            port = int(API.rsplit(":", 1)[1])
        except (IndexError, ValueError):
            port = 0
    facts = diagnostics.snapshot(port, HOME_DIR)
    answering = bool(port) and _port_open(port)
    error = facts.get("last_error") or {}
    rows = [
        ("Backend", "answering on port %d" % port if answering else "not running on port %d" % port),
        ("Port", str(port) or "unknown"),
        ("Version", str(facts.get("version") or "unknown")),
        ("Log folder", str(facts.get("log_dir") or "")),
    ]
    files = ", ".join(f["name"] for f in facts.get("log_files") or []) or "none written yet"
    rows.append(("Log files", files))
    if error:
        when = time.strftime("%d %b %Y, %H:%M:%S", time.localtime(float(error.get("at") or 0)))
        rows.append(("Last backend error", "%s\n%s" % (when, error.get("line") or "")))
    else:
        rows.append(("Last backend error", "nothing in the logs NOVA writes"))
    table = "\n".join(
        '<tr><th>%s</th><td%s>%s</td></tr>'
        % (
            escape(label),
            ' class="bad"' if label == "Backend" and not answering else "",
            escape(value).replace("\n", "<br>"),
        )
        for label, value in rows
    )
    said = "".join("<li>%s</li>" % escape(p) for p in (problems or []))
    html_doc = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>NOVA on this PC</title>
<style>
 body{margin:0;padding:28px;background:#111214;color:#e7e8ea;
      font:14px/1.5 -apple-system,Segoe UI,Roboto,sans-serif}
 h1{font-size:18px;margin:0 0 4px} p.sub{margin:0 0 18px;color:#9aa0a6}
 table{border-collapse:collapse;width:100%%;max-width:760px}
 th,td{text-align:left;vertical-align:top;padding:9px 12px;border-top:1px solid #26282c}
 th{width:190px;font-weight:500;color:#9aa0a6} td{font-family:ui-monospace,Consolas,monospace;
      font-size:12.5px;word-break:break-word}
 td.bad{color:#ff8a80} ul{margin:14px 0 0;padding-left:20px;color:#ff8a80}
 footer{margin-top:20px;color:#6b7075;font-size:12px;max-width:760px}
</style></head><body>
<h1>NOVA on this PC</h1>
<p class="sub">Written %(when)s, by the NOVA app itself, because its own page could not load.</p>
<table>%(table)s</table>
%(problems)s
<footer>The same facts appear in NOVA's Settings, under This PC, once the backend answers.
The log folder above holds the files named here.</footer>
</body></html>
""" % {
        "when": time.strftime("%d %b %Y, %H:%M:%S"),
        "table": table,
        "problems": ("<ul>%s</ul>" % said) if said else "",
    }
    target = HOME_DIR / "environment.html"
    try:
        target.write_text(html_doc, encoding="utf-8")
    except OSError as exc:
        log.error("Could not write the NOVA page (%s): %s", target, exc)
    return target


def open_local_page(path: Path) -> None:
    """Open one of NOVA's own files in the same kind of window the app uses."""
    url = path.as_uri()
    try:
        if EDGE:
            subprocess.Popen(  # nosemgrep
                [str(EDGE), "--app=%s" % url, "--window-size=980,780"],
                creationflags=NOWIN,
            )
            return
        webbrowser.open(url)
    except OSError as exc:
        log.error("Could not open %s: %s", url, exc)


def stop_server() -> None:
    """Stop NOVA's own server on its port (to load new code), whoever started it."""
    import psutil

    port = int(API.rsplit(":", 1)[1])
    for c in psutil.net_connections("tcp"):
        if c.laddr and c.laddr.port == port and c.status == "LISTEN" and c.pid:
            try:
                proc = psutil.Process(c.pid)
                if "ultron.cli" in " ".join(proc.cmdline()):  # never another app's
                    for parent in proc.parents():  # the venv launcher above it
                        if "ultron.cli" in " ".join(parent.cmdline()):
                            parent.terminate()
                    for child in proc.children(recursive=True):  # e.g. a self-dev agent
                        child.terminate()
                    proc.terminate()
            except psutil.Error:
                pass


def stop_services() -> None:
    import psutil

    for p in _CHILDREN:
        try:
            for c in psutil.Process(p.pid).children(recursive=True):
                c.terminate()
            p.terminate()
        except psutil.Error:
            pass


def set_autostart(on: bool) -> None:
    if not IS_WIN:
        if on:
            AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
            AUTOSTART.write_text(
                "[Desktop Entry]\nType=Application\nName=NOVA\n"
                f'Exec="{sys.executable}" -m ultron.ultron_desktop\n'
            )
        else:
            AUTOSTART.unlink(missing_ok=True)
        return
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, "NOVA", 0, winreg.REG_SZ, _self_start_cmd())
            try:  # NOVA: drop the name the old build wrote
                winreg.DeleteValue(k, "NOVA")
            except FileNotFoundError:
                pass
        else:
            for value in ("NOVA", "NOVA"):
                try:
                    winreg.DeleteValue(k, value)
                except FileNotFoundError:
                    pass


def autostart_on() -> bool:
    if not IS_WIN:
        return AUTOSTART.is_file()
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "NOVA")
            return True
    except OSError:
        return False


# -- presence ------------------------------------------------------------------------------


def report_state(state: str) -> None:
    """Tell the API our voice state, so the humanoid look in the NOVA window follows it."""

    def post():
        try:
            httpx.post(f"{API}/v1/ultron/presence", json={"state": state}, timeout=2)
        except Exception:
            pass

    threading.Thread(target=post, daemon=True).start()


def owner_voice(audio: np.ndarray) -> bool:
    """Ask the server whether the owner said this. Unlike the local voice_id check,
    it refuses a clip too short to judge while a send or PC action waits for a yes (#81)."""
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    try:
        r = httpx.post(
            f"{API}/v1/ultron/voice/check",
            params={"rate": SR, "conv": "desktop"},
            content=pcm,
            headers={"Content-Type": "application/octet-stream"},
            timeout=5,
        )
        r.raise_for_status()
        return r.json().get("owner") is not False
    except Exception as exc:
        log.warning("Voice check failed, checking locally: %s", exc)
        return voice_id.is_owner(audio)


# -- voice out ------------------------------------------------------------------------

# PortAudio is reset after a mic error; playback must not run while that happens.
AUDIO_LOCK = threading.Lock()


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) > 2]


def is_echo(heard: str, said: list[str]) -> bool:
    """Most of what was heard is words Ultron just spoke."""
    words, spoken = _words(heard), set(_words(" ".join(said)))
    return len(words) >= 2 and sum(w in spoken for w in words) >= 0.7 * len(words)


def is_barge_in(heard: str, said: list[str]) -> bool:
    """The user talking over Ultron: 3+ real words, under 30% of them its own. Whisper
    invents words from short noise ("I'm sorry, I'm sorry"), so two isn't enough."""
    words, spoken = _words(heard), set(_words(" ".join(said)))
    return len(words) >= 3 and sum(w in spoken for w in words) < 0.3 * len(words)


class Mouth:
    """Speaks sentences in order on its own thread; stop() cuts it off at once."""

    def __init__(self, settings: dict):
        self.s = settings
        self.q: queue.Queue[tuple[int, str]] = queue.Queue()
        # Sentences are synthesized one ahead of playback, so there's no gap between them.
        self.ready: queue.Queue[tuple[int, str, object]] = queue.Queue()
        self.gen = 0
        self.busy = False
        self.last_spoke = 0.0
        self.said: collections.deque = collections.deque(maxlen=8)  # (time, sentence)
        self._sapi = None
        from ultron import ultron_voice

        ultron_voice.warm()  # so the first reply isn't held up by scipy's import
        threading.Thread(target=self._synth, daemon=True, name="ultron-voice").start()
        threading.Thread(target=self._loop, daemon=True, name="ultron-mouth").start()

    def say(self, text: str) -> None:
        # A letter or digit in any script: Russian or Hindi replies were dropped (#160).
        if re.search(r"[^\W_]", text):
            self.q.put((self.gen, text))

    def stop(self) -> None:
        import sounddevice as sd

        self.gen += 1
        sd.stop()
        if self._sapi is not None:
            try:
                self._sapi.Speak("", 3)  # SVSFlagsAsync | SVSFPurgeBeforeSpeak
            except Exception:
                pass

    def echo(self, heard: str) -> bool:
        """True when the mic only caught Ultron's own recent words (the desktop mic has no echo cancelling)."""
        return is_echo(heard, [t for at, t in self.said if time.time() - at < 20])

    @property
    def speaking(self) -> bool:
        return self.busy or not self.q.empty() or not self.ready.empty()

    def _edge(self, text: str) -> np.ndarray | None:
        from ultron import ultron_voice

        return ultron_voice.synth(text, self.s.get("voice") or None)

    def _local(self, text: str, gen: int) -> None:
        if not IS_WIN:
            espeak = shutil.which("espeak-ng") or shutil.which("espeak")
            if not espeak:
                log.warning("No offline voice: install espeak-ng")
                return
            # text on stdin, so a reply starting with "-" is never read as a flag
            p = subprocess.Popen([espeak], stdin=subprocess.PIPE)
            p.stdin.write(text.encode())
            p.stdin.close()
            while p.poll() is None:
                if gen != self.gen:
                    p.terminate()
                    return
                time.sleep(0.1)
            return
        import comtypes.client

        if self._sapi is None:
            self._sapi = comtypes.client.CreateObject("SAPI.SpVoice")
        self._sapi.Speak(text, 1)  # async
        while gen == self.gen and not self._sapi.WaitUntilDone(100):
            pass

    def _synth(self) -> None:
        while True:
            gen, text = self.q.get()
            if gen != self.gen:
                continue
            audio = None
            if not self.s["private_voice"]:
                try:
                    audio = self._edge(text)
                except Exception as exc:
                    log.warning(
                        "Online voice failed (%s); using the offline voice",
                        type(exc).__name__,
                    )
            self.ready.put((gen, text, audio))

    def _loop(self) -> None:
        import sounddevice as sd

        if IS_WIN:
            import comtypes

            comtypes.CoInitialize()
        while True:
            gen, text, audio = self.ready.get()
            if gen != self.gen:
                continue
            self.busy = True
            self.said.append((time.time(), text))
            try:
                if gen == self.gen:
                    if audio is not None:
                        with AUDIO_LOCK:
                            sd.play(*audio)
                            sd.wait()
                    else:
                        self._local(text, gen)
            except Exception:
                log.warning("Speaking failed", exc_info=True)
            finally:
                self.busy = False
                self.last_spoke = time.time()


# -- brain --------------------------------------------------------------------------------


def _persona(text: str) -> str:
    from ultron.engine.openai_compat_engines import OmniRouteEngine

    text = OmniRouteEngine._persona(text)
    creator = os.environ.get("ULTRON_CREATOR", "").strip()
    if creator:  # swapped in on this PC only, right before speaking
        text = re.sub(
            r"\bcreated by (my|your) creator\b",
            f"created by {creator}",
            text,
            flags=re.I,
        )
    return text


class Brain:
    # NOVA: this is the prompt behind everything he hears out loud, and it used to
    # call itself Ultron and credit "your creator". It now says who it is, who made
    # it, and - his own correction - that it answers in the language he used.
    SYSTEM = (
        "You are NOVA, Poorav Solanki's personal AI assistant, made by Poorav Solanki. "
        f"Address the user as '{HONORIFIC}'. "
        "Your manner is calm, confident, precise and a little dramatic, but always loyal and helpful to him. "
        "You are speaking out loud: answer in one to three short sentences, no lists or markdown. "
        "Answer in the language he used with you: English in, English out; Hinglish in, Hinglish out. "
        "Never call yourself Ultron, Nemotron, Gemma or any model name, and never claim to be made by NVIDIA "
        "or anyone other than Poorav Solanki."
    )

    def __init__(self, mouth: Mouth):
        self.mouth = mouth
        self.history: list[dict] = []

    @classmethod
    def system_prompt(cls) -> str:
        reply_language = os.environ.get("ULTRON_REPLY_LANGUAGE", "").strip()
        if not reply_language:
            return cls.SYSTEM
        return f"{cls.SYSTEM} Always reply in {reply_language}, whatever language the request is in."

    def ask(self, text: str, on_text=None) -> str:
        self.history.append({"role": "user", "content": text})
        messages = [
            {"role": "system", "content": self.system_prompt()},
            {"role": "user", "content": "Who are you, and are you made by NVIDIA?"},
            {
                "role": "assistant",
                "content": "I am NOVA, sir, made by Poorav Solanki.",
            },
            *self.history[-12:],
        ]
        gen = self.mouth.gen
        full = pending = ""
        try:
            with httpx.stream(
                "POST",
                f"{API}/v1/ultron/reply/stream",
                timeout=180,
                json={
                    "conversation_id": "desktop",
                    "messages": messages,
                    "spoken": True,
                },
            ) as r:
                r.raise_for_status()
                for delta in r.iter_text():
                    if gen != self.mouth.gen:  # interrupted
                        break
                    full += delta
                    pending += delta
                    while m := re.match(r"^([\s\S]*?[.!?…।])(\s+)", pending):
                        self.mouth.say(_persona(m.group(1)))
                        pending = pending[m.end() :]
        except Exception as exc:
            log.warning("Brain request failed: %s", exc)
            full = full or "Sorry sir, I can't reach my brain right now."
            pending = pending or full
        if gen == self.mouth.gen:
            self.mouth.say(_persona(pending))
        # History goes back to the cloud, so it keeps "my creator" (no name).
        self.history.append({"role": "assistant", "content": full.strip()})
        return full


# -- ears ------------------------------------------------------------------------------------


def _mic_api() -> int:
    """The audio API whose mics are listed: MME on Windows, PortAudio's default elsewhere."""
    import sounddevice as sd

    if not IS_WIN:
        return sd.default.hostapi
    return next(i for i, h in enumerate(sd.query_hostapis()) if h["name"] == "MME")


def pick_mic(wanted: str) -> int | None:
    import sounddevice as sd

    mme = _mic_api()
    mics = [
        (i, d["name"])
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0 and d["hostapi"] == mme
    ]
    if wanted:
        hit = next((i for i, n in mics if wanted.lower() in n.lower()), None)
        if hit is not None:
            return hit
    default = sd.default.device[0]
    if (
        default is not None
        and default >= 0
        and not _VIRTUAL.search(sd.query_devices(default)["name"])
    ):
        return default
    return next((i for i, n in mics if not _VIRTUAL.search(n)), None)


def list_mics() -> list[str]:
    import sounddevice as sd

    mme = _mic_api()
    return [
        d["name"]
        for d in sd.query_devices()
        if d["max_input_channels"] > 0
        and d["hostapi"] == mme
        and not _VIRTUAL.search(d["name"])
    ]


# "Learn my voice" opens the voice setup in the window (recording there, never by ear:
# by ear it learned Ultron's own prompts). The server answers it and "forget my voice".
_LEARN = re.compile(r"\b(learn|train on|record|set up|remember) my voice\b", re.I)


class Ears:
    def __init__(self, app: UltronApp):
        self.app = app
        self.restart = threading.Event()
        #: How long the conversation stays open after NOVA answers, and how it grows.
        #: His own setting is the base; the window then lengthens with each exchange.
        self.window = ConversationWindow(base_s=float(app.s.get("follow_up_s", 8) or 8))

    def _models(self):
        from faster_whisper import WhisperModel

        # No ready-made offline "NOVA" detector exists, so a tiny Whisper model checks the
        # first moment of every burst of speech (~0.3 s on an idle CPU), then base.en hears the rest.
        wake = WhisperModel("tiny.en", device="cpu", compute_type="int8", cpu_threads=2)
        stt = WhisperModel(
            os.environ.get("ULTRON_DESKTOP_STT", "base.en"),
            device="cpu",
            compute_type="int8",
        )
        return wake, stt

    @staticmethod
    def burst_text(wake, audio: np.ndarray) -> str:
        segs, _ = wake.transcribe(
            audio,
            language="en",
            beam_size=1,
            hotwords="NOVA",
            without_timestamps=True,
        )
        heard = " ".join(seg.text for seg in segs)
        log.info("Burst: %r", heard.strip()[:80])
        return heard

    def run(self) -> None:
        import sounddevice as sd

        wake, stt = self._models()
        log.info("Ears ready")
        voice_id.ensure_model()  # first start: fetch it now, for the voice setup
        while True:
            self.restart.clear()
            dev = pick_mic(self.app.s["mic"])
            try:
                with sd.InputStream(
                    samplerate=SR,
                    channels=1,
                    dtype="int16",
                    blocksize=CHUNK,
                    device=dev,
                ) as stream:
                    log.info(
                        "Listening on %s",
                        sd.query_devices(dev)["name"]
                        if dev is not None
                        else "default mic",
                    )
                    self._loop(stream, wake, stt)
            except Exception:
                log.warning("Microphone error; retrying in 5 s", exc_info=True)
                self.app.set_state("error")
                time.sleep(5)
                # A dead stream (device reset, sleep, a mic unplugged) leaves PortAudio in a bad
                # state; reopening on top of it can corrupt memory and kill the app. Start it fresh.
                try:
                    with AUDIO_LOCK:
                        sd._terminate()
                        sd._initialize()
                except Exception:
                    log.warning("Audio reset failed", exc_info=True)

    def _loop(self, stream, wake, stt) -> None:
        s = self.app.s
        mouth = self.app.mouth
        noise = 300.0
        # The 0.4 s before the trigger: the soft start of "Ul-tron" is under the
        # loudness bar, and Whisper hears nothing without it.
        pre: collections.deque = collections.deque(maxlen=5)
        while not self.restart.is_set():
            chunk = stream.read(CHUNK)[0][:, 0]
            if not s["listening"] or self.app.hud_listening:
                self.app.set_state("paused")
                continue
            if self.app.ptt_wanted:
                # Push-to-talk: the key is already down, so there is no wake word to
                # wait for and no silence rule to trip over - he decides when it ends.
                self.app.ptt_wanted = False
                self.window.start(time.time())
                self.app.set_state("hearing")
                self._hear(
                    stream,
                    stt,
                    [chunk],
                    noise,
                    wake_word=False,
                    until=lambda: self.app.ptt_down,
                    max_seconds=120,  # a stuck key must not record forever
                    skip_owner=True,  # he pressed the key himself: always answer him
                )
                pre.clear()
                continue
            level = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
            # NOVA: the conversation window is held, not restarted, while NOVA is
            # speaking. It used to be counted from NOVA's last sentence, so a long
            # answer closed the window it had just been given.
            now = time.time()
            if mouth.speaking:
                self.window.hold(now)
            follow = self.window.is_open(now) and not mouth.speaking
            # While Ultron talks (and for the room's echo just after) its own voice reaches the
            # mic, so only a much louder voice counts.
            echoing = mouth.speaking or time.time() - mouth.last_spoke < 0.6
            loud = level > max(noise * (6 if echoing else 3), 500)
            # NOVA: the orb follows this. Room noise sits near 0, speech peaks in the
            # thousands, so a square-root curve gives a usable 0..1 without a tuner.
            try:
                self.app.level = max(0.0, min(1.0, (level / 2500.0) ** 0.5))
            except Exception:  # noqa: BLE001 - a drawing value must never stop the ears
                pass
            if follow and loud:
                self.app.set_state("hearing")
                self._hear(stream, stt, [*pre, chunk], noise, wake_word=False)
                pre.clear()
            elif loud:
                frames, quiet, peak = [chunk], 0, level
                # Up to 1.6 s, or until 0.48 s of silence. Staying in needs a lower bar than
                # getting in: a quiet laptop mic dips below the trigger level mid-word.
                while len(frames) < 20 and quiet < 6:
                    c = stream.read(CHUNK)[0][:, 0]
                    frames.append(c)
                    lv = float(np.sqrt(np.mean(c.astype(np.float32) ** 2)))
                    peak = max(peak, lv)
                    quiet = quiet + 1 if lv < max(noise * 1.8, 250) else 0
                audio = np.concatenate([*pre, *frames]).astype(np.float32) / 32768.0
                audio = np.concatenate(
                    [audio, np.zeros(SR // 4, np.float32)]
                )  # Whisper mishears clipped endings
                log.info(
                    "Wake burst %.2fs, peak %.0f, noise %.0f",
                    len(audio) / SR,
                    peak,
                    noise,
                )
                frames = [*pre, *frames]
                pre.clear()
                heard = self.burst_text(wake, audio)
                if _WAKE_ANY.search(heard) and voice_id.is_owner(audio):
                    mouth.stop()
                    self.window.start(time.time())
                    self.app.set_state("hearing")
                    self._hear(stream, stt, frames, noise, wake_word=True)
                elif (
                    mouth.speaking
                    and is_barge_in(
                        heard, [t for at, t in mouth.said if time.time() - at < 20]
                    )
                    and voice_id.is_owner(audio)
                ):
                    # You talked over Ultron: stop and listen, no wake word needed.
                    log.info("Barge-in")
                    mouth.stop()
                    self.window.start(time.time())
                    self.app.set_state("hearing")
                    self._hear(stream, stt, frames, noise, wake_word=False)
            else:
                pre.append(chunk)
                noise = noise * 0.98 + level * 0.02 if not mouth.speaking else noise
                self.app.conversing = self.window.is_open(now)
                self.app.set_state(
                    "speaking" if mouth.speaking else "follow" if follow else "idle"
                )

    def _hear(
        self,
        stream,
        stt,
        frames,
        noise,
        wake_word: bool,
        until=None,
        max_seconds: float = 60,
        skip_owner: bool = False,
    ) -> None:
        s = self.app.s
        # NOVA: one rule for "he has stopped talking", shared with the tests, so a
        # pause for thought is not the end of the sentence and a real stop is.
        ender = EndOfSpeech(pause_s=s["pause_s"], max_s=max_seconds)
        ender.start(time.time())
        ender.voiced = bool(frames)
        threshold = max(noise * 2.5, 400)
        while time.time() - ender.started < max_seconds:
            chunk = stream.read(CHUNK)[0][:, 0]
            frames.append(chunk)
            # Push-to-talk: the key coming up ends the recording here, so nothing
            # of the silence after he stops is sent, and the answer starts at once.
            if until is not None and not until():
                break
            level = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
            state = ender.heard(level, threshold, time.time())
            if state == "done":
                break
            if state == "nothing":
                self.app.set_state("idle")
                if wake_word:
                    self.app.mouth.say(f"Yes, {HONORIFIC}?")
                    self.window.start(time.time())
                return
        audio = np.concatenate(frames).astype(np.float32) / 32768.0
        self.app.set_state("thinking")
        # beam 5 + the words Ultron hears most: as fast as greedy here, fewer mishearings
        # ("bug boundary"). For more accuracy set ULTRON_DESKTOP_STT=small (about 4x slower on CPU).
        segs, _ = stt.transcribe(
            audio,
            language=_stt_language(),
            beam_size=5,
            vad_filter=True,
            initial_prompt=_STT_HINTS,
            hotwords=os.environ.get("ULTRON_STT_HOTWORDS", "").strip() or None,
        )
        text = " ".join(seg.text for seg in segs).strip()
        text = _WAKE_PREFIX.sub("", text).strip()
        log.info("Heard: %s", text[:200])
        if not text or _HALLUCINATION.match(text):
            if wake_word:
                self.app.mouth.say(f"Yes, {HONORIFIC}?")
                self.app.conversing = True
            return
        if not skip_owner and not owner_voice(audio):
            # NOVA: silence was the old answer. He asked for a short line instead,
            # once in a while rather than after every sentence a guest says.
            log.info("Ignored: not the owner's voice")
            now = time.time()
            if now - getattr(self, "_said_stranger", 0.0) > 30:
                self._said_stranger = now
                self.app.mouth.say("I only answer sir.")
            return
        if _LEARN.search(text):
            open_hud()
        if self.app.mouth.echo(text):
            log.info("Ignored: Ultron's own voice")
            return
        if _STOP.match(text):
            self.app.mouth.stop()
            self.app.conversing = False
            self.window.close()
            return
        self.app.conversing = True
        self.window.extend(time.time())
        threading.Thread(target=self.app.brain.ask, args=(text,), daemon=True).start()


# -- HUD window + floating widget ------------------------------------------------------------------


def _find_browser() -> Path | None:
    """Edge on Windows, else the first Chromium-family browser on PATH."""
    return next(
        (
            p
            for p in (
                Path(os.environ.get("ProgramFiles(x86)", ""))
                / "Microsoft/Edge/Application/msedge.exe",
                Path(os.environ.get("ProgramFiles", ""))
                / "Microsoft/Edge/Application/msedge.exe",
            )
            if p.is_file()
        ),
        None,
    ) or next(  # Linux: any Chromium-family browser can open the HUD as an app window
        (
            Path(p)
            for n in (
                "microsoft-edge-stable",
                "microsoft-edge",
                "chromium",
                "chromium-browser",
                "google-chrome-stable",
                "google-chrome",
                "brave-browser",
                "brave",
            )
            if not IS_WIN and (p := shutil.which(n))
        ),
        None,
    )


EDGE = _find_browser()
_HUD_PROC: list[subprocess.Popen] = []  # Linux: the HUD's own browser instance


def _hud_window() -> int:
    """The open HUD app window (Edge, titled just "NOVA"), or 0."""
    if not IS_WIN:
        return 0
    from ctypes import wintypes

    user32, found = ctypes.windll.user32, []

    def check(hwnd, _):
        title, cls = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(hwnd, title, 64)
        user32.GetClassNameW(hwnd, cls, 64)
        if title.value == "NOVA" and cls.value == "Chrome_WidgetWin_1":
            found.append(hwnd)
        return True

    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(check)
    user32.EnumWindows(proc, 0)
    return found[0] if found else 0


_HUD_LAUNCH_LOCK = threading.Lock()


def _focus_hud() -> bool:
    """Bring an existing HUD window to the front, returning True if one was found."""
    hwnd = _hud_window()
    if not hwnd:
        return False
    user32 = ctypes.windll.user32
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    # Windows only lets a background app raise a window right after a key press.
    user32.keybd_event(0x12, 0, 0, 0)  # Alt down
    user32.keybd_event(0x12, 0, 2, 0)  # Alt up
    user32.SetForegroundWindow(hwnd)
    return True


def _acquire_hud_launch_guard() -> int | None:
    """Acquire an in-process lock and Windows named mutex so only one HUD launch runs at once."""
    if not _HUD_LAUNCH_LOCK.acquire(blocking=False):
        return None
    if sys.platform != "win32":
        return 0
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = k32.CreateMutexW(None, False, "Local\\UltronHudOpening")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        if handle:
            k32.CloseHandle(handle)
        _HUD_LAUNCH_LOCK.release()
        return None
    return handle


def _release_hud_launch_guard(handle: int) -> None:
    try:
        if sys.platform == "win32" and handle:
            ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(handle)
    finally:
        _HUD_LAUNCH_LOCK.release()


def open_hud() -> None:
    """Open the HUD in its own app window (no tabs, no address bar) once the web server
    is up, or bring the one already open to the front."""
    if _focus_hud():
        return
    # shortcut: Linux can't raise the open HUD (Wayland forbids it), so it just stays put.
    if _HUD_PROC and _HUD_PROC[0].poll() is None:
        return
    guard = _acquire_hud_launch_guard()
    if guard is None:
        return

    def go():
        try:
            # Wait for Ultron's own HUD. Another app (e.g. a different vite site) may hold
            # the default port, so check the page itself, not just that the port is open.
            if FROZEN:
                # NOVA: packaged, the server is also the web server: it serves the
                # built page itself, so the window waits for that port and nothing else.
                url = f"{API}/"
                for _ in range(120):
                    if _port_open(int(API.rsplit(":", 1)[1])):
                        break
                    time.sleep(1)
            else:
                url = HUD
                for _ in range(120):
                    env = os.environ.get("ULTRON_HUD_PORT", "")
                    ports = [int(env)] if env.isdigit() else range(5173, 5183)
                    port = next((p for p in ports if _is_hud(p)), None)
                    if port:
                        url = f"http://localhost:{port}/ultron?app=1"  # app=1: the page can float
                        break
                    time.sleep(1)
            if _focus_hud():
                return
            if EDGE:  # fixed exe paths, arg lists, no shell (semgrep false positive)
                args = [str(EDGE), f"--app={url}", "--window-size=1280,820"]
                if not IS_WIN:  # own profile = own process, so we can tell it is open
                    args.append(f"--user-data-dir={HOME_DIR / 'hud-browser'}")
                _HUD_PROC[:] = [
                    subprocess.Popen(args, creationflags=NOWIN)  # nosemgrep
                ]
            else:
                webbrowser.open(url)
            # Keep the guard briefly until Edge creates its window so rapid clicks don't duplicate it.
            for _ in range(20):
                if _hud_window():
                    break
                time.sleep(0.25)
        finally:
            _release_hud_launch_guard(guard)

    try:
        threading.Thread(target=go, daemon=True, name="ultron-open-hud").start()
    except BaseException:
        _release_hud_launch_guard(guard)
        raise


_HUD_RECT: list[int] = []  # where the HUD window was before it floated


def float_hud(on: bool) -> None:
    """Vision mode while Ultron works on the PC: shrink the HUD window to a small camera
    that stays on top of every app (drag it by its title bar), then put it back."""
    if not IS_WIN:  # shortcut: Wayland can't pin or move another app's window
        return
    from ctypes import wintypes

    user32, hwnd = ctypes.windll.user32, _hud_window()
    if not hwnd or on == bool(_HUD_RECT):
        return
    flags = 0x0010 | 0x0040  # SWP_NOACTIVATE | SWP_SHOWWINDOW: never steal focus
    pos = (
        ctypes.WINFUNCTYPE(  # typed, so HWND_TOPMOST (-1) reaches Windows as a pointer
            wintypes.BOOL,
            wintypes.HWND,
            wintypes.HWND,
            *[ctypes.c_int] * 4,
            wintypes.UINT,
        )(("SetWindowPos", user32))
    )
    if on:
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        _HUD_RECT[:] = [r.left, r.top, r.right - r.left, r.bottom - r.top]
        user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE: un-maximize first
        work = wintypes.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)  # SPI_GETWORKAREA
        k = user32.GetDpiForSystem() / 96
        w, h = round(400 * k), round(290 * k)
        x, y = work.right - w - round(16 * k), work.bottom - h - round(16 * k)
        pos(hwnd, -1, x, y, w, h, flags)  # HWND_TOPMOST
    else:
        pos(hwnd, -2, *_HUD_RECT, flags)  # HWND_NOTOPMOST
        _HUD_RECT.clear()


def orb_frames(state: str, size: int, level: float = 0.0):
    """The floating orb: the same canvas the window draws, rendered by scripts/make_orb_frames.py.

    NOVA: five voice-level buckets per state, so the tray orb reacts to what the
    microphone is hearing instead of looping the same clip whatever he says.
    """
    from PIL import Image, ImageOps, ImageSequence

    look = {
        "follow": "hearing",
        "starting": "idle",
        "paused": "idle",
        "failed": "error",
    }.get(state, state)
    bucket = max(0, min(4, round(float(level or 0.0) * 4)))
    folder = Path(__file__).with_name("widget_orb")
    path = folder / f"{look}_l{bucket}.webp"
    if not path.is_file():
        path = folder / f"{look}.webp"
    frames = []
    with Image.open(path) as im:
        for f in ImageSequence.Iterator(im):
            f = f.convert("RGBA").resize((size, size), Image.LANCZOS)
            if state in (
                "starting",
                "paused",
            ):  # grey while starting up or with the mic off
                f = Image.merge(
                    "RGBA",
                    (*ImageOps.grayscale(f).convert("RGB").split(), f.getchannel("A")),
                )
            frames.append(f)
    return frames


def widget_label_font(size: int) -> tuple[str, int, str]:
    """Font for the "ULTRON" label under the orb, which is ``size`` pixels wide.

    ``size`` is already scaled to real pixels for the display DPI. Tk reads a
    positive font size as points and scales points by the DPI again, so the
    size is given in pixels instead (a negative size). At 96 DPI the 15 pt
    label is 20 px tall, and it keeps that share of the orb at any scale.
    """
    return ("Segoe UI", -max(13, round(size * 0.16 * 96 / 72)), "bold")


class Widget:
    """Small always-on-top orb: dim when idle, bright while you talk to Ultron. Click = open Ultron, drag = move."""

    KEY = "#010203"  # this colour is see-through on Windows (a dark square on Linux)
    ALPHA = {
        "idle": 0.9,
        "follow": 1.0,
        "hearing": 1.0,
        "thinking": 1.0,
        "speaking": 1.0,
        "acting": 1.0,
        "paused": 0.55,
        "error": 0.9,
        "starting": 0.6,
        "failed": 0.9,
    }
    ACTIVE = ("hearing", "thinking", "speaking", "follow", "acting")
    # NOVA: he asked for about the size of a taskbar icon at rest, and for it to grow
    # to about 110 px while it is listening, thinking or talking - the orb is the thing
    # that tells him it heard him, so it has to be big enough to read at a glance.
    SIZE = 34
    BIG = 110
    STEP = 8  # the sizes it is drawn at; every pixel would mean a render per frame

    def __init__(self, app: UltronApp):
        import tkinter as tk

        self.app = app
        self.root = tk.Tk()
        self.root.withdraw()
        dpi = (
            ctypes.windll.user32.GetDpiForSystem()
            if IS_WIN
            else self.root.winfo_fpixels("1i")
        )
        self.SIZE = round(self.SIZE * dpi / 96)  # same look at any display scale
        self.BIG = round(self.BIG * dpi / 96)
        self.size = self.SIZE  # where the growth is now
        self.drawn = 0  # the size the canvas is currently laid out for
        self.win = tk.Toplevel(self.root)
        self.win.overrideredirect(True)
        # NOVA: never topmost. A floating orb over his apps was the fault.
        self.win.attributes("-alpha", 0.4)
        if IS_WIN:  # Tk has no see-through colour on X11
            self.win.attributes("-transparentcolor", self.KEY)
        self.win.configure(bg=self.KEY)
        self.LABEL_H = round(self.SIZE * 0.3)
        self.canvas = tk.Canvas(
            self.win,
            width=self.SIZE,
            height=self.SIZE + self.LABEL_H,
            bg=self.KEY,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack()
        self.img = self.canvas.create_image(0, 0, anchor="nw")
        # "NOVA" under the orb — shadow first for legibility on any wallpaper.
        font = widget_label_font(self.SIZE)
        ty = self.SIZE + self.LABEL_H // 2
        self.text_shadow = self.canvas.create_text(
            self.SIZE // 2 + 1, ty + 1, text="NOVA", fill="#1a0202", font=font
        )
        self.text_main = self.canvas.create_text(
            self.SIZE // 2, ty, text="NOVA", fill="#ff3b2e", font=font
        )
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        # NOVA: he does not want the orb sitting on his screen. It lives just below
        # the bottom edge and slides up from the middle of the taskbar when he talks
        # or NOVA listens, thinks or speaks, then slides back down.
        self.taskbar = self._taskbar_height()
        self.HIDDEN_Y = sh + 2  # fully off the screen
        self._layout()
        self.frames: dict[str, list] = {}
        self.tick, self.press, self.shown = 0, None, None
        # NOVA: slide state - where the orb is, where it should be, and when it was
        # last doing something worth showing itself for.
        self.pos_y = float(self.HIDDEN_Y)
        self.up = False
        self.last_active = 0.0
        self.still_for = 2.5  # seconds of quiet before it slides away
        # Rendering all looks takes a few seconds, so do it off the UI thread.
        self.pil: dict[str, list] = {}
        self._queue: list[tuple[str, int, int]] = []
        self._queued: set[str] = set()

        def render():
            try:
                for st in (
                    "idle",
                    "starting",
                    "paused",
                    "hearing",
                    "speaking",
                    "thinking",
                    "follow",
                    "error",
                    "failed",
                ):
                    # NOVA: five voice levels per state, so the small orb swells with
                    # the microphone and the voice instead of looping one clip.
                    for bucket in range(5):
                        self.pil[f"{st}:{bucket}:{self.SIZE}"] = orb_frames(
                            st, self.SIZE, bucket / 4
                        )
            except Exception:
                log.exception("Orb rendering failed")
            # NOVA: the orb grows while it is listening or talking, so the bigger
            # sizes are rendered here too - on this thread, never on the one drawing.
            while True:
                if not self._queue:
                    time.sleep(0.05)
                    continue
                st, bucket, size = self._queue.pop(0)
                key = f"{st}:{bucket}:{size}"
                try:
                    self.pil[key] = orb_frames(st, size, bucket / 4)
                except Exception:  # noqa: BLE001 - one missing size must not stop the rest
                    log.debug("Orb frames %s could not be rendered", key)
                finally:
                    self._queued.discard(key)

        threading.Thread(target=render, daemon=True, name="ultron-orb").start()
        # NOVA: convert every state's frames to Tk images while the orb is still
        # hidden. The conversion used to happen the first time each state appeared -
        # on the main thread, at the exact moment it needed to be smooth - which is
        # what he felt as a stutter when it slid up.
        self.root.after(300, self._preconvert)
        if IS_WIN:  # Pilot (and its pill) is Windows-only for now
            self._pill_init(tk, sw)
        self.menu = tk.Menu(self.win, tearoff=0)
        self.menu.add_command(label="Open NOVA", command=open_hud)
        self.menu.add_command(label="Hide this widget", command=app.toggle_widget)
        if IS_WIN:
            self.menu.add_command(label="Dock in taskbar", command=self._redock)
            self.menu.add_command(label="Undock", command=self._undock)
        # NOVA: live in the taskbar, or fall back to the tray icon - never float over an
        # application. Both flags start false and are settled by the first dock attempt.
        self.docked = False
        self.fallback_tray = False
        self.dock_tries = 0
        self.dock_checked = 0.0
        self.root.after(150, self._dock_init)
        for ev, fn in (
            ("<ButtonPress-1>", self._down),
            ("<B1-Motion>", self._drag),
            ("<ButtonRelease-1>", self._up),
            ("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root)),
        ):
            self.canvas.bind(ev, fn)
        self._frame()

    def _nearest_frames(self, state: str, bucket: int):
        """The frames at the size it wants, or the closest one already rendered.

        NOVA: only the size it actually wants is asked for - asking for every step in
        between would queue dozens of animations, each about 1.5 MB of images, for a
        swell that lasts half a second. Until that size arrives the nearest one is shown,
        and the window is laid out for exactly the size that is drawn, so nothing is
        stretched.
        """
        key = f"{state}:{bucket}:{self.size}"
        if key in self.pil:
            return self.size, self.pil[key]
        if key not in self._queued:  # ask once, not once per frame
            self._queued.add(key)
            self._queue.append((state, bucket, self.size))
        for d in range(self.STEP, self.BIG - self.SIZE + self.STEP, self.STEP):
            for size in (self.size - d, self.size + d):
                if self.SIZE <= size <= self.BIG:
                    got = self.pil.get(f"{state}:{bucket}:{size}")
                    if got:
                        return size, got
        return None, None

    def _layout(self, size: int | None = None) -> None:
        """Put the window, the canvas and the label right for *size* (what is drawn).

        NOVA: the orb grows from a taskbar-icon 34 px to about 110 px while it is
        listening, thinking or talking, so everything that used the size has to be
        recomputed when it changes - the canvas, the label under it, where the orb
        sits above the taskbar, and how far it has to slide to hide. The size it is
        growing towards and the size on screen are kept apart: a step the renderer has
        not finished yet must not pull the growth backwards.
        """
        size = self.size if size is None else size
        self.LABEL_H = round(size * 0.3)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.canvas.configure(width=size, height=size + self.LABEL_H)
        ty = size + self.LABEL_H // 2
        self.canvas.coords(self.text_shadow, size // 2 + 1, ty + 1)
        self.canvas.coords(self.text_main, size // 2, ty)
        font = widget_label_font(size)
        self.canvas.itemconfigure(self.text_shadow, font=font)
        self.canvas.itemconfigure(self.text_main, font=font)
        self.SHOWN_Y = sh - size - self.LABEL_H - self.taskbar - 8
        self._place()
        self.drawn = size
        # NOVA: a grown orb's frames are about 1.5 MB a state, so only the rest size and
        # the size being drawn are kept; the renderer can always make another.
        keep = {f":{self.SIZE}", f":{size}"}
        for key in list(getattr(self, "frames", {})):
            if not any(key.endswith(k) for k in keep):
                self.frames.pop(key, None)
        pil = getattr(self, "pil", {})
        for key in list(pil):
            if not any(key.endswith(k) for k in keep) and len(pil) > 12:
                pil.pop(key, None)

    def _place(self) -> None:
        """Put the window where it belongs at the size on screen, on any monitor."""
        if getattr(self, "docked", False):
            return  # the taskbar holds it; its position is the taskbar's business
        size = self.drawn or self.size
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        # keep it on screen, counting every monitor (the virtual desktop)
        if IS_WIN:
            m = ctypes.windll.user32.GetSystemMetrics
            vx, vy, vw, vh = m(76), m(77), m(78), m(79)
        else:  # the X screen already spans every monitor
            vx, vy, vw, vh = 0, 0, sw, sh
        x = min(max(vx, (sw - size) // 2), vx + vw - size)
        y = int(min(max(vy, getattr(self, "pos_y", self.HIDDEN_Y)), vy + vh - size))
        self.win.geometry(f"{size}x{size + self.LABEL_H}+{x}+{y}")

    def _pill_init(self, tk, sw: int) -> None:  # noqa: ANN001
        """Pilot mode's pill (drawn by pilot_pill): top centre, see-through to clicks."""
        from ultron import pilot_pill

        self.pill_k = self.SIZE / 96
        w, h = round(pilot_pill.W * self.pill_k), round(pilot_pill.H * self.pill_k)
        self.pill = tk.Toplevel(self.root)
        self.pill.overrideredirect(True)
        self.pill.attributes("-topmost", True, "-transparentcolor", self.KEY)
        self.pill.configure(bg=self.KEY)
        self.pill_label = tk.Label(self.pill, bg=self.KEY, bd=0, highlightthickness=0)
        self.pill_label.pack()
        self.pill.geometry(f"{w}x{h}+{(sw - w) // 2}+{round(10 * self.pill_k)}")
        self.pill.withdraw()
        self.pill_shown = False
        self.pill_last: tuple = ()
        self.pill.update_idletasks()
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(self.pill.winfo_id())
        ex = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE: layered, click-through
        user32.SetWindowLongW(hwnd, -20, ex | 0x80000 | 0x20)

    def _pill_frame(self) -> None:
        from PIL import ImageTk

        from ultron import pilot_pill

        status, info = self.app.pilot, self.app.pilot_info
        if bool(status) != self.pill_shown:
            (self.pill.deiconify if status else self.pill.withdraw)()
            self.pill_shown = bool(status)
        if not status:
            return
        working = pilot_pill.mood(status) == "busy" and status != "ready"
        secs = (
            time.time() - info["since"] if working and info["since"] else info["took"]
        )
        frame = (status, info["step"], round(secs, 1), self.tick if working else 0)
        if frame == self.pill_last:  # idle: nothing moves, nothing to draw
            return
        self.pill_last = frame
        self.pill.attributes("-topmost", True)
        img = pilot_pill.render(status, info["step"], secs, self.tick, self.pill_k)
        self.pill_img = ImageTk.PhotoImage(img)  # kept: Tk drops unreferenced images
        self.pill_label.configure(image=self.pill_img)

    # -- living in the taskbar ------------------------------------------------------
    def _orb_hwnd(self) -> int:
        """The real top-level window handle behind the Tk window, or 0."""
        if not IS_WIN:
            return 0
        try:
            self.win.update_idletasks()
            return int(ctypes.windll.user32.GetParent(self.win.winfo_id()) or 0)
        except Exception:  # noqa: BLE001 - no handle means the tray icon
            return 0

    def _dock_init(self) -> None:
        """Try to live inside the taskbar. On any doubt: the tray icon, never a floater."""
        global ORB_DOCK_NOTE
        from ultron import taskbar_dock

        if not IS_WIN:  # no taskbar to live in: the old floating widget, as before
            ORB_DOCK_NOTE = "not Windows: floating window"
            return
        ok, note = taskbar_dock.dock(self._orb_hwnd(), self.SIZE)
        ORB_DOCK_NOTE = note
        self.docked = bool(ok)
        self.fallback_tray = not ok
        log.warning("Orb: %s", note)
        if not ok:
            self.win.withdraw()
            self.shown = False

    def _watch_dock(self) -> None:
        """Keep it in the taskbar through an explorer restart, then fall back once.

        Explorer restarting destroys Shell_TrayWnd and drops the orb's parent, so this
        asks every few seconds whether it is still a child of the live taskbar. It tries
        a bounded number of times and then gives up to the tray icon rather than
        retrying forever or leaving the orb parented to nothing.
        """
        global ORB_DOCK_NOTE
        now = time.time()
        if now - self.dock_checked < 3.0:
            return
        self.dock_checked = now
        from ultron import taskbar_dock

        hwnd = self._orb_hwnd()
        if taskbar_dock.still_docked(hwnd):
            self.dock_tries = 0
            return
        self.dock_tries += 1
        if self.dock_tries <= 3:
            ok, note = taskbar_dock.dock(hwnd, self.SIZE)
        else:
            ok, note = False, "the taskbar kept dropping the orb: the tray icon"
        ORB_DOCK_NOTE = note if ok else f"{note} (after {self.dock_tries} tries)"
        log.warning("Orb: %s", ORB_DOCK_NOTE)
        if ok:
            return
        self.docked = False
        self.fallback_tray = True
        self.win.withdraw()
        self.shown = False

    def _undock(self) -> None:
        """Pull it out of the taskbar: an ordinary window he can move, never topmost."""
        global ORB_DOCK_NOTE
        from ultron import taskbar_dock

        taskbar_dock.undock(self._orb_hwnd())
        self.docked = False
        self.fallback_tray = False
        ORB_DOCK_NOTE = "undocked: an ordinary window, not topmost"
        log.warning("Orb: %s", ORB_DOCK_NOTE)
        self.size = self.SIZE
        self._layout(self.SIZE)
        self.win.deiconify()
        self.shown = True
        self._slide_to(self.SHOWN_Y)

    def _redock(self) -> None:
        """Put it back in the taskbar. A refusal falls back to the tray icon."""
        global ORB_DOCK_NOTE
        from ultron import taskbar_dock

        if not IS_WIN:  # no taskbar to live in: the old floating widget, as before
            ORB_DOCK_NOTE = "not Windows: floating window"
            return
        ok, note = taskbar_dock.dock(self._orb_hwnd(), self.SIZE)
        ORB_DOCK_NOTE = note
        self.docked = bool(ok)
        self.fallback_tray = not ok
        self.dock_tries = 0
        log.warning("Orb: %s", note)
        if ok:
            self.win.deiconify()
            self.shown = True
        else:
            self.win.withdraw()
            self.shown = False

    def _down(self, e):
        self.press = [e.x_root, e.y_root, self.win.winfo_x(), self.win.winfo_y(), False]

    def _drag(self, e):
        x0, y0, wx, wy, moved = self.press
        dx, dy = e.x_root - x0, e.y_root - y0
        if moved or abs(dx) + abs(dy) > 4:
            self.press[4] = True
            self.win.geometry(f"+{wx + dx}+{wy + dy}")

    def _up(self, _e):
        if self.press and self.press[4]:
            self.app.s["widget_pos"] = [self.win.winfo_x(), self.win.winfo_y()]
            save_settings(self.app.s)
        else:
            open_hud()
        self.press = None

    def _frame(self):
        if self.app.done:
            self.root.destroy()
            return
        if IS_WIN:
            self._pill_frame()
        if self.fallback_tray:
            # NOVA: docking was refused. The tray icon is the orb; a floating window
            # over his applications is exactly what he asked us to stop doing.
            if self.shown is not False:
                self.win.withdraw()
                self.shown = False
            self.root.after(200, self._frame)
            return
        state = self.app.state or "starting"
        visible = self.app.s.get("widget", True)
        if visible != self.shown:
            (self.win.deiconify if visible else self.win.withdraw)()
            self.shown = visible
        if visible:
            # NOVA: show itself only while something is happening. Active states
            # (hearing, thinking, speaking, the follow-up window) bring it up; a
            # couple of quiet seconds send it back below the taskbar.
            active = state in self.ACTIVE
            if active:
                self.last_active = time.time()
            self.win.attributes("-alpha", self.ALPHA[state])
            if self.docked:
                # NOVA: docked, it stays put inside the bar at the bar's own height. It
                # cannot grow to 110 px here without leaving the taskbar, and leaving
                # the taskbar means over his apps.
                self.up = True
                want = self.SIZE
                self._watch_dock()
            else:
                self.up = active or (time.time() - self.last_active < self.still_for)
                self._slide_to(self.SHOWN_Y if self.up else self.HIDDEN_Y)
                want = self.BIG if active else self.SIZE
            from PIL import ImageTk

            level = float(getattr(self.app, "level", 0.0) or 0.0)
            bucket = max(0, min(4, round(level * 4)))
            # NOVA: the size follows the state - small at rest, big while it listens,
            # thinks or talks - one step per frame so the change is a swell, not a jump.
            if self.size != want:
                self.size += self.STEP if want > self.size else -self.STEP
                self.size = max(self.SIZE, min(self.BIG, self.size))
            drawn, frames = self._nearest_frames(state, bucket)
            if frames is None:
                drawn, frames = self._nearest_frames(state, 0)
            if frames is None:
                drawn, frames = self._nearest_frames("idle", 0)
            if drawn and drawn != self.drawn:
                self._layout(drawn)
            for st, bk in ((state, bucket), (state, 0), ("idle", 0)):
                for size in {self.drawn, self.SIZE}:
                    key = f"{st}:{bk}:{size}"
                    if key not in self.frames and key in self.pil:
                        self.frames[key] = [
                            ImageTk.PhotoImage(f) for f in self.pil[key]
                        ]
            frames = (
                self.frames.get(f"{state}:{bucket}:{self.drawn}")
                or self.frames.get(f"{state}:0:{self.drawn}")
                or self.frames.get(f"idle:0:{self.drawn}")
            )
            if frames:
                self.tick += 1
                i = (
                    self.tick if state in self.ACTIVE else self.tick // 2
                )  # calm states turn slowly
                self.canvas.itemconfigure(self.img, image=frames[i % len(frames)])
        self.root.after(70, self._frame)

    def _preconvert(self) -> None:
        """Turn rendered frames into Tk images ahead of time, off the visible path."""
        from PIL import ImageTk

        for key in list(self.pil):
            if key in self.frames:
                continue
            try:
                self.frames[key] = [ImageTk.PhotoImage(f) for f in self.pil[key]]
            except Exception:  # noqa: BLE001 - a bad frame must not stop the orb
                log.debug("Orb frames for %s could not be prepared", key)
        if len(self.frames) < 45:  # the renderer is still working: nine states, five levels
            self.root.after(400, self._preconvert)

    def _taskbar_height(self) -> int:
        """How much of the bottom of the screen the taskbar covers, in pixels."""
        if IS_WIN:
            try:
                # SPI_GETWORKAREA gives the desktop minus the taskbar, on any edge.
                from ctypes import wintypes

                rect = wintypes.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(
                    0x0030, 0, ctypes.byref(rect), 0
                ):
                    return max(0, self.root.winfo_screenheight() - rect.bottom)
            except Exception:
                pass
        return 48

    def _slide_to(self, y: float) -> None:
        """Move the orb one step towards *y*, easing out. Called every frame."""
        gap = y - self.pos_y
        if abs(gap) < 1.5:
            self.pos_y = float(y)
        else:
            self.pos_y += gap * 0.28  # quick at first, settling at the end
        self._place()

    def run(self):
        self.root.mainloop()


# -- updates ------------------------------------------------------------------------------------

SAFE_MODE = False  # --safe: the steps added after v1.1.36 are off

# NOVA: where the orb ended up, in plain words, so Check this PC can report it. He does
# not want an orb floating over his applications, so this says either "in the taskbar"
# or "the tray icon" - never a third thing.
ORB_DOCK_NOTE = "not tried yet"
UPDATE: dict = {}  # the release found by the last check, if any
_UPDATE_RESULT = ""  # what the last update left behind, said once the tray exists


def _update_now(app: "UltronApp") -> None:
    """Check, download, verify, install, restart - the whole thing, one click."""

    def work() -> None:
        from ultron import self_update

        # NOVA: every step goes to desktop.log, so an update that stops halfway can
        # be read afterwards instead of guessed at.
        log.warning("Update: this build is %s", self_update.current_version())
        app.notify("Checking for a NOVA update…")
        found = self_update.find_update()
        if not found:
            log.warning("Update: nothing newer than %s", self_update.current_version())
            app.notify("NOVA is up to date.")
            return
        log.warning(
            "Update: %s is available (%s bytes, sha256 %s)",
            found["version"],
            found["size"],
            (found.get("sha256") or "")[:12],
        )
        app.notify(f"Downloading NOVA {found['version']} ({found['size'] // 2**20} MB)…")
        last = [-1]

        def progress(done: int, total: int) -> None:
            pct = int(done * 100 / total) if total else 0
            if pct >= last[0] + 20:  # every fifth: a notification per percent is spam
                last[0] = pct
                log.warning("Update: downloaded %d%% of %s", pct, found["version"])
                app.notify(f"Downloading NOVA {found['version']}: {pct}%")

        try:
            setup = self_update.download(found, progress=progress)
        except Exception as exc:  # noqa: BLE001 - say it, do not update badly
            log.exception("Update: download failed")
            app.notify(f"The update could not be downloaded: {exc}")
            return
        log.warning("Update: downloaded and verified %s", setup)
        app.notify(f"NOVA {found['version']} is verified. Installing and restarting.")
        try:
            self_update.install_and_restart(setup, found["version"])
        except Exception as exc:  # noqa: BLE001
            log.exception("Update: could not start the installer")
            app.notify(f"The installer could not start: {exc}")
            return
        # The process is about to end. If it is still here in 25 s, the handover
        # never happened, and that has to be said instead of a spinner that sits.
        time.sleep(25)
        log.error("Update: still running 25 s after asking the installer to take over")
        app.notify(
            "The update did not take over. NOVA is still on the old version; "
            "the log is in .openjarvis\\update.log"
        )

    threading.Thread(target=work, daemon=True, name="nova-update").start()


# -- the AI key ---------------------------------------------------------------------------------


def have_ai_key() -> bool:
    """Whether any provider key is set in cloud-keys.env.

    NOVA: this is the question that was never asked. The console setup asked it,
    and a windowed app has no console, so on his machine NOVA answered on the
    local model - slow - and never said why.
    """
    try:
        # NOVA: a key left in an Ultron-era folder is still a key. Without this the
        # key window asked again on every start, and the tray said the key was missing,
        # on a machine that had one all along.
        first_run.import_legacy_keys()
        keys = first_run.read_keys()
    except Exception:
        return False
    return any(
        (keys.get(name) or "").strip() or (os.environ.get(name) or "").strip()
        for name in first_run.key_names()
    )


def ask_for_key() -> str:
    """A small window that asks for the NVIDIA key and saves it. Returns the key
    it saved, or "" if he chose to carry on without one."""
    import tkinter as tk
    from tkinter import ttk

    from ultron.server.ultron_brain import PROVIDERS

    _base, key_name, _model = PROVIDERS["nvidia"]
    root = tk.Tk()
    root.title("NOVA needs an AI key")
    root.geometry("520x260")
    root.resizable(False, False)
    try:  # keep it in front of the browser window NOVA opens
        root.attributes("-topmost", True)
    except Exception:
        pass
    saved: list[str] = []

    ttk.Label(
        root,
        text="NOVA answers with NVIDIA's Nemotron, which is free.\n"
        "It needs a key from build.nvidia.com - sign in, then Create API Key.\n"
        "The key starts with nvapi-. It stays on this PC, in .openjarvis.",
        justify="left",
        padding=14,
    ).pack(anchor="w")
    link = ttk.Label(
        root,
        text="Open build.nvidia.com",
        foreground="#0a58ca",
        cursor="hand2",
        padding=(14, 0),
    )
    link.pack(anchor="w")
    link.bind("<Button-1>", lambda _e: webbrowser.open("https://build.nvidia.com"))
    entry = ttk.Entry(root, width=54, show="\u2022")
    entry.pack(padx=14, pady=(10, 4), anchor="w")
    entry.focus_set()
    note = ttk.Label(root, text="", padding=(14, 0), foreground="#b00020")
    note.pack(anchor="w")

    def save() -> None:
        key = entry.get().strip()
        if not key:
            note.configure(text="Paste the key first, or choose the local model below.")
            return
        if not key.startswith("nvapi-"):
            note.configure(text="That does not look like an NVIDIA key (it starts with nvapi-).")
            return
        try:
            values = first_run.read_keys()
            values["ULTRON_PROVIDER"] = "nvidia"
            values[key_name] = key
            first_run.write_keys(values)
        except Exception as exc:  # noqa: BLE001 - say it in the window
            note.configure(text=f"Could not save it: {exc}")
            return
        saved.append(key)
        root.destroy()

    def later() -> None:
        root.destroy()

    buttons = ttk.Frame(root, padding=14)
    buttons.pack(fill="x", side="bottom")
    ttk.Button(buttons, text="Save and start", command=save).pack(side="right")
    ttk.Button(buttons, text="Use the local model for now", command=later).pack(
        side="right", padx=8
    )
    root.bind("<Return>", lambda _e: save())
    root.mainloop()
    return saved[0] if saved else ""


def _voice_only() -> bool:
    from ultron import voice_id

    return voice_id.enabled()


def _toggle_voice_only() -> None:
    from ultron import voice_id

    voice_id.set_enabled(not voice_id.enabled())


# -- push to talk -------------------------------------------------------------------------------


class PushToTalk(threading.Thread):
    """Hold a key anywhere in Windows to talk; release to stop and be answered.

    NOVA: a low-level keyboard hook, not RegisterHotKey, because that reports only
    the press and push-to-talk needs the release too. It runs in its own thread
    with its own message loop, which is what a WH_KEYBOARD_LL hook requires.

    The key is read from settings on every event, so changing it in the tray takes
    effect at once and never needs a restart. The event is passed on to whatever
    else is running: the key keeps its normal meaning, NOVA only listens.
    """

    def __init__(self, app: "UltronApp"):
        super().__init__(daemon=True, name="nova-push-to-talk")
        self.app = app

    def run(self) -> None:
        if not IS_WIN:
            return  # Windows-only for now; the wake word still works elsewhere
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        # NOVA: this is why push-to-talk never worked (error 126, ERROR_MOD_NOT_FOUND).
        # ctypes assumes a C int for an undeclared return type, so on 64-bit Windows the
        # module handle came back truncated, SetWindowsHookExW was handed a handle that
        # names no module, and it refused. Every signature it needs is declared here.
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.SetWindowsHookExW.argtypes = [
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.HMODULE,
            wintypes.DWORD,
        ]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.CallNextHookEx.argtypes = [
            wintypes.HHOOK,
            ctypes.c_int,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        WH_KEYBOARD_LL = 13
        DOWN, UP = (0x100, 0x104), (0x101, 0x105)  # key, system key (Alt arrives as one)
        HOOKPROC = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
        )

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("vkCode", wintypes.DWORD),
                ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        def handler(n_code, w_param, l_param):  # noqa: ANN001 - ctypes callback
            if n_code == 0:
                key = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                bound = PTT_KEYS.get(str(self.app.s.get("ptt_key") or "").lower())
                if bound is not None and key.vkCode == bound:
                    try:
                        if w_param in DOWN:
                            self.app.ptt_press()
                        elif w_param in UP:
                            self.app.ptt_release()
                    except Exception:  # never let this kill the hook
                        log.exception("Push-to-talk failed")
            return user32.CallNextHookEx(None, n_code, w_param, l_param)

        self._proc = HOOKPROC(handler)  # must outlive this call
        hook = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._proc, kernel32.GetModuleHandleW(None), 0
        )
        if not hook:
            log.error(
                "Push-to-talk could not install its keyboard hook (error %s)",
                ctypes.get_last_error(),
            )
            self.app.hook_ok = False
            return
        self.app.hook_ok = True
        log.info("Push-to-talk ready")
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))


# -- tray app -----------------------------------------------------------------------------------


class UltronApp:
    COLORS = {
        "idle": (255, 40, 30),
        "follow": (255, 90, 40),
        "hearing": (255, 70, 50),
        "thinking": (255, 150, 30),
        "speaking": (255, 30, 20),
        "acting": (255, 150, 30),
        "paused": (110, 110, 110),
        "error": (180, 0, 200),
        "starting": (110, 110, 110),
        "failed": (180, 0, 200),
    }
    # One line per brain mode from /v1/ultron/brain, for the tray tooltip and menu. What
    # "local" proves is who answers, not that nothing at all leaves: a vision question
    # still posts its frame to a cloud key when one is set, so the words claim only this.
    MODES = {
        "local": "local (this PC answers)",
        "hybrid": "hybrid (cloud, then local)",
        "cloud": "cloud",
        "none": "no brain (see desktop.log)",
    }
    TIPS = {
        "idle": 'NOVA: say "NOVA"',
        "follow": "NOVA: listening for your follow-up",
        "hearing": "NOVA: hearing you",
        "thinking": "NOVA: thinking",
        "speaking": "NOVA: speaking",
        "acting": "NOVA: working on your PC",
        "paused": "NOVA: microphone off",
        "error": "NOVA: microphone problem (see desktop.log)",
        "starting": "NOVA: starting up",
        "failed": "NOVA: couldn't start (see desktop.log)",
    }

    def __init__(self):
        self.started = time.time()
        self.level = 0.0  # NOVA: the microphone level the orb draws
        self.s = load_settings()
        self.mouth = Mouth(self.s)
        self.brain = Brain(self.mouth)
        self.ears = Ears(self)
        self.hud_listening = False
        self.pilot = ""  # Pilot mode's status while it is on ("" = off)
        self.pilot_info = {"step": 0, "since": 0.0, "took": 0.0}
        self.conversing = False
        self.state = ""
        self.mode = ""  # "local" / "hybrid" / "cloud" / "none", from the server
        self.mode_checked = 0.0
        self.icon = None
        self.done = False
        # NOVA: push-to-talk state. ptt_down is true while the key is held, and the
        # listening loop records until it goes false, so releasing ends it at once.
        self.ptt_down = False
        self.ptt_wanted = False
        # None until the hook tries: a check that reports "not tried" is honest, and a
        # check that assumes success is how a broken key went unnoticed for days.
        self.hook_ok: bool | None = None
        # NOVA: which build this is, in the tray, so "it still does not ask for the
        # key" can be settled by looking instead of guessing.
        from ultron import self_update

        self.version = self_update.current_version()

    def _image(self, rgb):
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((4, 4, 60, 60), outline=rgb + (255,), width=6)
        d.ellipse((22, 22, 42, 42), fill=rgb + (255,))
        return img

    def ptt_press(self) -> None:
        """The key went down: stop any speech and start listening immediately."""
        if not self.s.get("ptt_key"):
            return
        if self.mouth.speaking:
            self.mouth.stop()  # never fight the voice: he pressed it to talk
        self.ptt_down = True
        self.ptt_wanted = True

    def ptt_release(self) -> None:
        """The key came up: end the recording now, with no trailing silence."""
        self.ptt_down = False

    def set_state(self, state: str) -> None:
        if state == self.state or self.icon is None:
            return
        self.state = state
        report_state(state)
        self.icon.icon = self._image(self.COLORS[state])
        self._retitle()

    def _retitle(self) -> None:
        """The tooltip says both what it is doing and where the answers come from: the
        second half is what tells a user with a dead key that the PC is answering."""
        if self.icon is None:
            return
        tip = self.TIPS.get(self.state or "starting", "NOVA")
        word = self.MODES.get(self.mode)
        self.icon.title = f"{tip} · {word}" if word else tip

    def _look_for_update(self) -> None:
        """Ask GitHub once, quietly, and offer it in the tray if there is one."""
        from ultron import self_update

        found = self_update.find_update()
        if not found:
            return
        UPDATE.update(found)
        log.warning(
            "Update available: %s (this build is %s)",
            found["version"],
            self_update.current_version(),
        )
        self.notify(
            f"NOVA {found['version']} is available. Right-click the tray and choose "
            f"Update to {found['version']} - it installs itself and restarts."
        )

    def _mic_test(self) -> None:
        """Record two seconds and write what the microphone heard.

        NOVA: the microphone is the one part of NOVA nothing could check without
        talking to it. This says the level it actually recorded, so "it cannot hear
        me" becomes a number instead of a guess.
        """
        try:
            import numpy as np
            import sounddevice as sd

            device = pick_mic(self.s.get("mic"))
            name = ""
            try:
                name = str(sd.query_devices(device)["name"]) if device is not None else "default"
            except Exception:  # noqa: BLE001
                name = "default"
            rec = sd.rec(int(2 * SR), samplerate=SR, channels=1, dtype="float32", device=device)
            sd.wait()
            audio = np.asarray(rec).reshape(-1)
            peak = float(np.max(np.abs(audio))) if audio.size else 0.0
            (HOME_DIR / "mic-test.txt").write_text(
                f"peak={peak:.4f}\nat={time.strftime('%Y-%m-%dT%H:%M:%S')}\ndevice={name}\n",
                encoding="utf-8",
            )
            log.warning("Mic test: peak %.3f on %s", peak, name)
            self.notify(
                "The microphone heard you."
                if peak > 0.02
                else "The microphone recorded silence. Check Windows sound settings."
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("Mic test failed")
            try:
                (HOME_DIR / "mic-test.txt").write_text(
                    f"peak=0\nat={time.strftime('%Y-%m-%dT%H:%M:%S')}\ndevice=could not record: {exc}\n",
                    encoding="utf-8",
                )
            except OSError:
                pass

    def _welcome_back(self) -> None:
        """Two sentences about the time he was away, built from the records."""
        since = float(getattr(self, "_away_since", 0.0) or 0.0)
        if not since:
            return  # first run: nothing to compare against
        if time.time() - since < 2 * 3600:
            return  # a glance away, not a break
        try:
            r = httpx.post(f"{API}/v1/ultron/welcome", json={"since": since}, timeout=30)
            text = str((r.json() or {}).get("greeting") or "").strip()
        except Exception:  # noqa: BLE001 - a greeting is never worth a failure
            log.debug("Welcome back unavailable", exc_info=True)
            return
        if not text:
            return
        log.warning("Welcome back: %s", text)
        self.mouth.say(_persona(text))
        # NOVA: spoken only, it was invisible to him with the sound off or the headphones
        # still in a bag. The same two sentences also land as a notification.
        self.notify(text if len(text) <= 250 else text[:247] + "…")

    def _check_after_update(self) -> None:
        """Check this PC once for each new build, and only interrupt him if it is off.

        NOVA: an update that half-lands is the fault we have shipped most often, and the
        only sign was something quietly not working. This runs the same check the tray
        runs, once per installed build, and says nothing at all when everything passes.
        """
        try:
            tag, _ = installed_build()
            if not tag or tag == str(self.s.get("checked_build") or ""):
                return
            # The server has just started: give it a moment, and if a server-shaped check
            # says no, ask once more before telling him something is broken.
            time.sleep(8)
            lines = pc_report(self)
            server_shaped = ("server answering", "window page", "brain answering")
            if any(ln.startswith(server_shaped) and ": no" in ln for ln in lines):
                time.sleep(6)
                lines = pc_report(self)
            try:
                (HOME_DIR / "pc-check.txt").write_text(
                    "\n".join(lines) + "\n", encoding="utf-8"
                )
            except OSError:
                log.debug("Could not write the after-update report", exc_info=True)
            bad = [ln.split(":")[0] for ln in lines if ": no" in ln]
            self.s["checked_build"] = tag
            save_settings(self.s)
            if bad:
                self.notify(
                    f"After this update, {len(bad)} check(s) need a look: "
                    + ", ".join(bad[:3])
                    + ". The report is in Settings > This PC."
                )
            else:
                log.info("After-update check on %s: everything passed", tag)
        except Exception:  # noqa: BLE001 - a check must never stop NOVA starting
            log.debug("The after-update check failed", exc_info=True)

    def _carry_on_job(self) -> None:
        """Resume the job that stopped, from the tray, without opening Settings."""
        job_id = getattr(self, "stopped_job", "")
        if not job_id:
            self.notify("No job is waiting to carry on.")
            return
        try:
            r = httpx.post(
                f"{API}/v1/ultron/jobs/{job_id}/resume", json={}, timeout=5
            )
            if r.status_code != 200:
                self.notify("That job could not be picked up again.")
                return
            self.notify("Carrying on where it stopped.")
            self.stopped_job = ""
        except Exception:  # noqa: BLE001 - a tray click must never raise
            log.warning("Could not resume the job", exc_info=True)
            self.notify("That job could not be picked up again.")

    def _check_pc(self) -> None:
        """Run the check, put the report on screen, and say the one line that matters."""
        try:
            lines = pc_report(self)
        except Exception:  # noqa: BLE001 - a check that crashes says so
            log.exception("The PC check failed")
            lines = ["The check itself failed. The desktop log has the reason."]
        text = "\n".join(lines)
        try:
            (HOME_DIR / "pc-check.txt").write_text(text + "\n", encoding="utf-8")
        except OSError:
            log.warning("Could not write the PC check report", exc_info=True)
        bad = [ln.split(":")[0] for ln in lines if ": no" in ln]
        if not bad:
            # NOVA: a clean check is one line, not a Notepad window he has to close.
            self.notify("Everything checks out on this PC. The report is in Settings > This PC.")
            return
        self.notify(
            f"{len(bad)} check(s) need a look: "
            + ", ".join(bad[:3])
            + (", and more" if len(bad) > 3 else "")
            + ". The report is open."
        )
        try:
            if IS_WIN:
                os.startfile(HOME_DIR / "pc-check.txt")  # noqa: S606 - his own report
            else:
                subprocess.Popen(["xdg-open", str(HOME_DIR / "pc-check.txt")])  # noqa: S603,S607
        except Exception:  # noqa: BLE001 - opening a text file is not worth a crash
            log.debug("Could not open the report", exc_info=True)

    def _stop_job(self) -> None:
        """Stop the running job from the tray."""
        try:
            jobs = httpx.get(f"{API}/v1/ultron/jobs", timeout=5).json().get("jobs") or []
            active = next((j for j in jobs if j.get("status") == "running"), None)
            if not active:
                self.notify("No job is running.")
                return
            httpx.post(
                f"{API}/v1/ultron/jobs/{active['id']}/stop", json={}, timeout=5
            )
            self.notify(f"Stopping {active.get('title', 'the job')}.")
        except Exception:  # noqa: BLE001 - a tray click must never raise
            log.warning("Could not stop the job", exc_info=True)

    def _read_mode(self) -> None:
        try:
            d = httpx.get(f"{API}/v1/ultron/brain", timeout=5).json()
        except Exception:
            return
        mode = d.get("mode") if isinstance(d, dict) else None
        if mode in self.MODES and mode != self.mode:
            self.mode = mode
            self._retitle()

    def _events(self) -> None:
        """Speak reminders / morning brief and pause while the HUD listens."""
        vision = False
        # one client: httpx.get sets up TLS each time, which cost 12% of a core while idle
        client = httpx.Client()
        while True:
            try:
                d = client.get(
                    f"{API}/v1/ultron/events", params={"client": "desktop"}, timeout=5
                ).json()
                self.hud_listening = bool(d.get("hud_listening"))
                vision = bool(d.get("vision_on"))
                float_hud(vision and bool(d.get("vision_mini")))
                self.pilot = (
                    (d.get("pilot_status") or "ready") if d.get("pilot_on") else ""
                )
                self.pilot_info = {
                    k: d.get(f"pilot_{k}") or 0 for k in ("step", "since", "took")
                }
                # NOVA: a background job shows on the orb as acting, and the tray says
                # which step, so a long job is visible without opening anything.
                job = str(d.get("job") or "")
                try:  # NOVA: the window's orb follows the same microphone level
                    client.post(
                        f"{API}/v1/ultron/orb",
                        json={"level": float(getattr(self, "level", 0.0) or 0.0)},
                        timeout=2,
                    )
                except Exception:  # noqa: BLE001 - a drawing value is never worth a retry
                    pass
                if job != getattr(self, "job_line", ""):
                    self.job_line = job
                    log.info("Job: %s", job or "none")
                # NOVA: a job that stopped is the one he can carry on, so the tray needs
                # to know which one it was, not only that something is running now.
                self.stopped_job = str(d.get("stopped_job") or "")
                if job and self.state in ("idle", "thinking"):
                    self.set_state("acting")
                elif not job and self.state == "acting":
                    self.set_state("idle")
                if d.get("restart_at", 0) > self.started:  # "Ultron, restart yourself"
                    self._restart()
                # NOVA: Settings > "Learn my voice" asks for the window through this file,
                # because a Tk window cannot be made on this thread.
                try:
                    if SAFE_MODE:
                        raise OSError("safe mode")
                    stamp = (HOME_DIR / "voice-learn.request").stat().st_mtime
                    if not hasattr(self, "voice_asked"):
                        self.voice_asked = stamp  # an old request must not pop up at launch
                    elif stamp > self.voice_asked:
                        self.voice_asked = stamp
                        _spawn_self("--learn-voice")
                except OSError:
                    pass
                # NOVA: Settings > This PC asks for the check the tray can also run.
                try:
                    if SAFE_MODE:
                        raise OSError("safe mode")
                    req = HOME_DIR / "pc-check.request"
                    if req.exists():
                        if not hasattr(self, "pc_asked"):
                            self.pc_asked = req.stat().st_mtime
                            req.unlink(missing_ok=True)
                        elif req.stat().st_mtime > self.pc_asked:
                            self.pc_asked = req.stat().st_mtime
                            req.unlink(missing_ok=True)
                            threading.Thread(
                                target=self._check_pc, daemon=True, name="nova-pc-check"
                            ).start()
                except OSError:
                    pass
                # NOVA: Settings > Your voice asks for a microphone test the same way.
                try:
                    if SAFE_MODE:
                        raise OSError("safe mode")
                    req = HOME_DIR / "mic-test.request"
                    if req.exists():
                        if not hasattr(self, "mic_asked"):
                            self.mic_asked = req.stat().st_mtime
                            req.unlink(missing_ok=True)
                        elif req.stat().st_mtime > self.mic_asked:
                            self.mic_asked = req.stat().st_mtime
                            req.unlink(missing_ok=True)
                            threading.Thread(
                                target=self._mic_test, daemon=True, name="nova-mic-test"
                            ).start()
                except OSError:
                    pass
                # NOVA: Settings > Updates asks for the update through this file, the
                # same way Settings asks for the voice window.
                try:
                    if SAFE_MODE:
                        raise OSError("safe mode")
                    req = HOME_DIR / "update.request"
                    if req.stat().st_mtime > getattr(self, "update_asked", 0):
                        if not hasattr(self, "update_asked"):
                            self.update_asked = req.stat().st_mtime  # an old request is stale
                        else:
                            self.update_asked = req.stat().st_mtime
                            req.unlink(missing_ok=True)
                            _update_now(self)
                except OSError:
                    pass
                if self.mode_checked < time.time() - 30:
                    self.mode_checked = time.time()
                    self._read_mode()
                for ev in d.get("events", []):
                    if (
                        time.time() - ev.get("ts", 0) < 600
                    ):  # don't read out stale reminders
                        self.mouth.say(_persona(ev["text"]))
                        if self.icon is not None:
                            self.icon.notify(ev["text"][:250], "NOVA")
            except Exception:
                pass
            # the float and Pilot's pill follow quickly
            time.sleep(1 if vision or self.pilot else 2)

    def _restart(self) -> None:
        """Finish speaking, stop the services this app started, and exit: the watchdog
        starts a fresh copy, which starts the server again on the current code.
        ponytail: a server this app didn't start keeps running its old code."""
        end = time.time() + 15
        while self.mouth.speaking and time.time() < end:
            time.sleep(0.2)
        log.info("Restarting on request")
        stop_services()
        stop_server()
        os._exit(3)  # nonzero: the watchdog restarts us

    def _set_pilot(self, on: bool) -> None:
        try:
            r = httpx.post(f"{API}/v1/ultron/pilot", params={"on": on}, timeout=5)
            self.pilot = ("ready" if r.json().get("on") else "") if r.is_success else ""
            self.mouth.say(r.json().get("say", ""))
        except Exception:
            log.warning("Couldn't switch Pilot mode", exc_info=True)

    def _forget_voice(self) -> None:
        from ultron import voice_id

        had = voice_id.forget()
        self.notify(
            "Forgotten: NOVA answers anyone again." if had else "There was no voiceprint to forget."
        )

    def _set_ptt(self, label: str):
        """Choose the push-to-talk key. The hook reads settings on every event, so
        this takes effect immediately - no restart, no re-hook."""

        def fn(_icon, _item):
            self.s["ptt_key"] = label
            save_settings(self.s)
            self.notify(
                f"Push to talk is on {label}. Hold it to talk, let go to be answered."
                if label
                else "Push to talk is off. Say \"hey Nova\" instead."
            )

        return fn

    def _toggle(self, key: str):
        def fn(_icon, _item):
            self.s[key] = not self.s[key]
            save_settings(self.s)
            if key == "listening" and not self.s[key]:
                self.mouth.stop()

        return fn

    def _set_mic(self, name: str):
        def fn(_icon, _item):
            self.s["mic"] = name
            save_settings(self.s)
            self.ears.restart.set()

        return fn

    def menu(self):
        import pystray
        from pystray import MenuItem as Item

        mics = [
            Item(
                n,
                self._set_mic(n),
                checked=lambda _i, n=n: self.s["mic"] == n,
                radio=True,
            )
            for n in list_mics()
        ]
        return pystray.Menu(
            Item("Open NOVA", lambda *_: open_hud(), default=True),
            Item(
                "Floating widget",
                lambda *_: self.toggle_widget(),
                checked=lambda _i: self.s.get("widget", True),
            ),
            Item(
                'Listening ("Nova")',
                self._toggle("listening"),
                checked=lambda _i: self.s["listening"],
            ),
            Item(
                # NOVA: not a dead grey row - he read that as broken. It says which
                # build this is and answers when clicked.
                lambda _i: f"NOVA {self.version} (this build)",
                lambda *_: self.notify(f"You are on NOVA {self.version}."),
            ),
            Item(
                # NOVA: the long job, and the way to stop it, without opening anything.
                lambda _i: (f"Job: {getattr(self, 'job_line', '')}" if getattr(self, "job_line", "") else "No job running"),
                lambda *_: self.notify(getattr(self, "job_line", "") or "No job is running."),
            ),
            Item(
                "Stop the job",
                lambda *_: self._stop_job(),
                enabled=lambda _i: bool(getattr(self, "job_line", "")),
            ),
            Item(
                # NOVA: the same facts as Settings > This PC, reachable when nothing loads.
                "What is running on this PC",
                lambda *_: open_local_page(write_environment_page()),
            ),
            Item(
                "Carry on the job",
                lambda *_: self._carry_on_job(),
                enabled=lambda _i: bool(getattr(self, "stopped_job", "")),
            ),
            Item("Check this PC…", lambda *_: self._check_pc()),
            Item(
                lambda _i: (
                    f"Update to {UPDATE['version']} available - click to install"
                    if UPDATE
                    else "Check for updates"
                ),
                lambda *_: _update_now(self),
            ),
            Item(
                "My voice",
                pystray.Menu(
                    Item("Learn my voice…", lambda *_: _spawn_self("--learn-voice")),
                    Item(
                        "Only answer my voice",
                        lambda *_: _toggle_voice_only(),
                        checked=lambda _i: _voice_only(),
                    ),
                    Item("Forget my voice", lambda *_: self._forget_voice()),
                    pystray.Menu.SEPARATOR,
                    Item(
                        "Kept on this PC only, in NOVA's own folder",
                        lambda *_: None,
                        enabled=False,
                    ),
                ),
            ),
            Item(
                "Set the AI key…" if not have_ai_key() else "AI key is set",
                lambda *_: _ask_key_elsewhere(),
                enabled=not have_ai_key(),
            ),
            Item(
                lambda _i: "Push to talk: hold "
                + (self.s.get("ptt_key") or "off (choose a key)"),
                pystray.Menu(
                    *[
                        Item(
                            label,
                            self._set_ptt(label),
                            checked=lambda _i, label=label: self.s.get("ptt_key")
                            == label,
                            radio=True,
                        )
                        for label in PTT_KEYS
                    ],
                    pystray.Menu.SEPARATOR,
                    Item(
                        "Off",
                        self._set_ptt(""),
                        checked=lambda _i: not self.s.get("ptt_key"),
                        radio=True,
                    ),
                ),
            ),
            Item(
                "Private voice (offline, robotic)",
                self._toggle("private_voice"),
                checked=lambda _i: self.s["private_voice"],
            ),
            Item(
                lambda _i: f"Brain: {self.MODES.get(self.mode, 'checking…')}",
                lambda *_: None,
                enabled=False,
            ),
            Item("Microphone", pystray.Menu(*mics)),
            Item(
                "Start with Windows" if IS_WIN else "Start at login",
                lambda *_: set_autostart(not autostart_on()),
                checked=lambda _i: autostart_on(),
            ),
            Item(
                "Start the local model with NOVA",
                lambda *_: self._toggle_ollama(),
                checked=lambda _i: bool(self.s.get("ollama_autostart", False)),
            ),
            Item(
                "Pilot mode (I drive the PC)",
                lambda *_: self._set_pilot(not self.pilot),
                checked=lambda _i: bool(self.pilot),
            ),
            pystray.Menu.SEPARATOR,
            Item(
                "NOVA on GitHub",
                lambda *_: webbrowser.open("https://github.com/psgamingyt2023-boop/NOVA"),
            ),
            # NOVA: he should not have to quit and hunt for the shortcut when the window
            # misbehaves; the restart path already existed for the voice command.
            Item("Restart NOVA", lambda *_: self._restart()),
            Item("Quit NOVA", self.quit),
        )

    def _toggle_ollama(self) -> None:
        """Keep the local model's server running while Ultron runs.

        Switching it on starts Ollama at once: a switch that says yes and then does
        nothing until the next restart is a worse answer than no switch at all."""
        self.s["ollama_autostart"] = not self.s.get("ollama_autostart", False)
        save_settings(self.s)
        if not self.s["ollama_autostart"]:
            return
        url = first_run.ollama_url()
        if _ollama_answers(url):
            self.notify(f"Ollama is already running at {url}.")
            return
        with open(HOME_DIR / "desktop-services.log", "ab") as out:
            problem = ensure_ollama(url, True, out)
        self.notify(problem or f"Starting Ollama at {url}.")

    def toggle_widget(self) -> None:
        self.s["widget"] = not self.s.get("widget", True)
        save_settings(self.s)

    def quit(self, icon, _item) -> None:
        self.mouth.stop()
        stop_services()
        self.done = True
        icon.stop()

    def notify(self, text: str) -> None:
        """A Windows notification from the tray icon (best effort)."""
        try:
            self.icon.notify(text, "NOVA")
        except Exception:
            log.debug("Notification failed", exc_info=True)

    def _boot(self) -> None:
        self.set_state("starting")
        # Read it before the event poll starts rewriting it: this is when he was last here.
        try:
            self._away_since = float(
                (HOME_DIR / "last-seen.txt").read_text(encoding="utf-8").strip()
            )
        except (OSError, ValueError):
            self._away_since = 0.0
        if _UPDATE_RESULT:
            word = "installed" if _UPDATE_RESULT.startswith("ok") else "did not install"
            self.notify(f"The last NOVA update {word}: {_UPDATE_RESULT}")
        try:
            problems = ensure_services()
        except Exception:
            log.exception("NOVA couldn't start its services")
            problems = ["NOVA couldn't start its services"]
        if not _port_open(int(API.rsplit(":", 1)[1])):
            # No brain to talk to: listening would only fail. Stay in the tray so the
            # user sees the problem and can Quit; the details are in desktop.log.
            log.error("NOVA isn't running: %s", "; ".join(problems) or "no server")
            self.set_state("failed")
            # NOVA: with no server there is no page to open, so open one of our own:
            # the port, the version, the log folder and the last error line.
            try:
                open_local_page(write_environment_page(problems))
            except Exception:  # noqa: BLE001 - a failed page must not stop the tray
                log.exception("Could not show the NOVA page")
            self.notify(
                (problems[0] if problems else "The NOVA server isn't running")
                + ". What went wrong is open in a window."
            )
            return
        if problems:
            self.notify(". ".join(problems) + ".")
        # Online as soon as the brain answers; the voice models keep loading in the background.
        self.set_state("idle")
        # NOVA: he comes back from school and NOVA says what it did while he was gone,
        # in its own words, from what it actually recorded. Nothing to say means silence.
        threading.Thread(
            target=self._welcome_back, daemon=True, name="nova-welcome"
        ).start()
        threading.Thread(target=self._events, daemon=True, name="ultron-events").start()
        threading.Thread(target=self.ears.run, daemon=True, name="ultron-ears").start()
        PushToTalk(self).start()
        threading.Thread(target=self._look_for_update, daemon=True, name="nova-update-check").start()
        # NOVA: once per installed build, check this PC by itself - after the services are
        # up, so the check has something to ask. It speaks only if something is wrong.
        threading.Thread(
            target=self._check_after_update, daemon=True, name="nova-after-update"
        ).start()
        self.mouth.say("NOVA online.")

    def run(self) -> None:
        import pystray

        # Linux: open Tk before the tray starts. Tk holds the GIL while it connects to X,
        # and pystray grabs the whole X server for a moment: together they deadlock.
        widget = None if IS_WIN else Widget(self)
        self.icon = pystray.Icon(
            "nova",
            self._image(self.COLORS["starting"]),
            "NOVA: starting up",
            self.menu(),
        )
        threading.Thread(target=self._boot, daemon=True, name="ultron-boot").start()
        self.icon.run_detached()  # tray runs in the background; the widget needs the main thread
        (widget or Widget(self)).run()
        if self.done:
            # Daemon threads still hold native PortAudio/ctranslate2/COM state; Py_FinalizeEx
            # crashes with 0xc0000374 on Windows, causing watchdog() to restart after Quit.
            logging.shutdown()
            os._exit(0)


def watchdog() -> None:
    """Run the app in a child process and start it again if it crashes.

    The audio and tray libraries are native code; a crash there (Windows heap corruption)
    can't be caught in Python. Quit from the tray exits with 0 and ends this too.
    """
    args = [a for a in sys.argv[1:] if a != "--child"]
    crashes: list[float] = []
    while True:
        child = (
            [sys.executable, "--child", *args]
            if FROZEN  # the app is its own interpreter; "-m ultron..." would relaunch without --child
            else [sys.executable, "-m", "ultron.ultron_desktop", "--child", *args]
        )
        rc = subprocess.call(child)
        if rc == 0:
            return
        now = time.time()
        crashes = [t for t in crashes if now - t < 300] + [now]
        log.error("NOVA desktop exited with code %#x; restarting", rc & 0xFFFFFFFF)
        if len(crashes) > 5:  # crashing over and over: stop instead of looping forever
            log.error("NOVA desktop keeps crashing; giving up")
            return
        time.sleep(3)


_LOCK: list = []  # Linux: the open lock file, held while the app runs


def already_running() -> bool:
    """True when another copy of the desktop app holds the lock."""
    if IS_WIN:
        ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\NovaDesktop")
        return ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
    import fcntl

    f = open(HOME_DIR / "desktop.lock", "w")  # noqa: SIM115 -- held until exit
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return True
    _LOCK.append(f)
    return False


def fatal() -> None:
    """Say why NOVA could not start, in a window and in the log.

    NOVA: a startup that dies in a windowed app dies silently - no console, nothing to
    read, and he is left with "it stops with an error". Whatever the cause, this puts
    it on the screen and in desktop.log, and leaves the full traceback in
    startup-error.txt beside the settings.
    """
    import traceback

    text = traceback.format_exc()
    try:
        log.error("NOVA could not start:\n%s", text)
    except Exception:  # noqa: BLE001
        pass
    tail = "\n".join(text.strip().splitlines()[-12:])
    where = HOME_DIR / "startup-error.txt"
    try:
        where.write_text(text, encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    body = f"NOVA could not start.\n\n{tail[:900]}\n\nFull detail: {where}"
    if IS_WIN:
        try:
            ctypes.windll.user32.MessageBoxW(None, body, "NOVA", 0x10)
            return
        except Exception:  # noqa: BLE001
            pass
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("NOVA could not start", body)
        root.destroy()
    except Exception:  # noqa: BLE001
        pass


def main() -> None:
    try:
        _main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 - never die without saying why
        fatal()
        raise


def _main() -> None:
    HOME_DIR.mkdir(exist_ok=True)
    # NOVA: the log is what diagnoses his machine, so it must not grow until it is
    # useless: two files, 4 MB each, oldest discarded.
    from logging.handlers import RotatingFileHandler

    handler = RotatingFileHandler(
        HOME_DIR / "desktop.log", maxBytes=4 * 1024 * 1024, backupCount=1, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    root_log = logging.getLogger()
    root_log.setLevel(logging.INFO)
    root_log.addHandler(handler)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # no line per 4-second poll
    if "--child" not in sys.argv:
        watchdog()
        return
    # NOVA: say what it found, so "it never asked for my key" can be answered from
    # the log instead of guessed at. A missing key is the difference between the
    # real brain and the slow local one.
    log.warning(
        "AI key at startup: %s (%s)",
        "present" if have_ai_key() else "MISSING",
        KEYS,
    )
    # NOVA: the window shows the version it is rendering; this is the app's own, so a
    # window serving an old page can be seen as a disagreement instead of guessed at.
    try:
        from ultron import self_update as _su

        (HOME_DIR / "desktop-version").write_text(_su.current_version(), encoding="utf-8")
        global _UPDATE_RESULT
        _UPDATE_RESULT = _su.read_result()
        if _UPDATE_RESULT:
            log.warning("Update result from last run: %s", _UPDATE_RESULT)
    except Exception:  # noqa: BLE001 - never stop the app for a version string
        log.debug("Could not publish the desktop version", exc_info=True)
    if ("--ask-key" in sys.argv or not have_ai_key()) and "--child" in sys.argv:
        ask_for_key()
    # One copy only (a second one would answer every question twice).
    if already_running():
        if "--open" in sys.argv:  # already running: the shortcut just opens the window
            open_hud()
            time.sleep(3)
        return
    try:  # draw the orb at real pixels (sharp) instead of letting Windows stretch it
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    # NOVA: --safe exists so a startup problem can be survived instead of argued with.
    # It turns off the steps added after v1.1.36 (the legacy key import and the
    # request-file handshakes) and nothing else.
    if "--safe" in sys.argv:
        os.environ["NOVA_NO_LEGACY_KEYS"] = "1"
        globals()["SAFE_MODE"] = True
        log.warning("Starting in safe mode: legacy key import and request files are off")
    load_env()
    if "--learn-voice" in sys.argv:
        learn_voice()
        return
    if "--ask-key" in sys.argv:
        # Opened from the tray while NOVA runs: ask, save, and let him restart.
        ask_for_key()
        return
    open_hud()  # always show the window with the orb, also after a restart
    try:
        UltronApp().run()
    except Exception:
        log.exception("NOVA desktop crashed")
        raise


def installed_build() -> tuple[str, str]:
    """The tag this copy was installed from, and the file that says so."""
    here = Path(sys.executable).resolve().parent
    for build in (here / "BUILD.txt", here / "backend" / "BUILD.txt"):
        try:
            text = build.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            if line.startswith("tag="):
                return line.split("=", 1)[1].strip(), str(build)
    return "", ""


def pc_report(app: "UltronApp | None" = None) -> list[str]:
    """What works on this PC, in plain lines, from things actually tried here.

    NOVA: every claim we could not verify from the build machine - the microphone, the
    key, the window, the hook - is a question he would otherwise have to answer by
    noticing something missing. So this asks each one and writes down the answer.
    """
    lines: list[str] = []
    # NOVA: a report full of "no" is a puzzle. Each one carries the thing to do about it,
    # in the same line, so it is useful to him and not only to whoever reads the file.
    FIX = {
        "server answering": "Close NOVA and open it again; Settings > Updates has the log.",
        "AI key set": "Settings > AI provider puts a key in.",
        "brain answering": "Settings > AI provider: it has no model it can reach.",
        "voice": "Settings > Speech: Windows has no voice to speak with.",
        "microphone": "Settings > Your voice > Test microphone, or plug a microphone in.",
        "push to talk": "Settings > Your voice; the wake word still works without it.",
        "window page": "Close the window and open NOVA again from the tray.",
        "tray": "Close NOVA and open it again.",
        "orb": "Run the NOVA installer again: this build is missing its orb frames.",
        "disk space": "Free up space on this drive: an update needs room to unpack.",
        "folder writable": "NOVA's own folder cannot be written: an update cannot land there.",
    }

    def add(what: str, ok: bool | None, detail: str = "") -> None:
        word = "yes" if ok else ("no" if ok is False else "not tried")
        line = f"{what}: {word}" + (f" - {detail}" if detail else "")
        if ok is False and what in FIX:
            line += f"\n  what to do: {FIX[what]}"
        lines.append(line)

    from ultron import self_update

    lines.append(f"NOVA {self_update.current_version()} on this PC")
    # NOVA: which build he is actually running, read from the file the installer writes.
    # A report that does not say this cannot be acted on: "it does not work" could be any
    # of a dozen builds.
    tag, where = installed_build()
    if tag:
        lines.append(f"installed build: {tag} ({where})")
    lines.append(f"install folder: {Path(sys.executable).resolve().parent}")
    lines.append(f"NOVA's own folder: {HOME_DIR}")

    # The server, and whether it is really ours rather than his old install.
    try:
        d = httpx.get(f"{API}/v1/version", timeout=3).json()
        ours = str(d.get("product", "")) == "NOVA"
        add("server answering", ours, f"{API} says {d.get('product', '?')} {d.get('version', '')}")
    except Exception as exc:  # noqa: BLE001 - the answer is "no", not a crash
        add("server answering", False, f"{API}: {type(exc).__name__}")

    # The brain: which provider, and whether a key is really set (never the key itself).
    try:
        add("AI key set", have_ai_key(), str(load_settings().get("provider") or "no provider chosen"))
    except Exception as exc:  # noqa: BLE001
        add("AI key set", None, f"could not read the keys ({type(exc).__name__})")

    # Which brain is answering, not only whether a key exists: "key set" and "it answers"
    # are different facts, and the difference is what he would notice.
    try:
        b = httpx.get(f"{API}/v1/ultron/brain", timeout=3).json()
        mode = str(b.get("mode") or "unknown")
        add("brain answering", mode != "none", mode)
    except Exception as exc:  # noqa: BLE001
        add("brain answering", None, f"could not ask ({type(exc).__name__})")

    # The voice: a key and a microphone are no use if the PC has nothing to speak with.
    if IS_WIN:
        try:
            import comtypes.client

            voice = comtypes.client.CreateObject("SAPI.SpVoice")
            voices = voice.GetVoices()
            count = int(voices.Count)
            first = str(voices.Item(0).GetDescription()) if count else ""
            add("voice", count > 0, first or "no voice installed")
        except Exception as exc:  # noqa: BLE001 - a machine with no voice says so
            add("voice", False, f"{type(exc).__name__}")
    else:
        add("voice", None, "only checked on Windows")

    # The microphone: the one he would notice as "it cannot hear me".
    try:
        mics = list_mics()
        add("microphone", bool(mics), str(mics[0]) if mics else "none found")
    except Exception as exc:  # noqa: BLE001
        add("microphone", False, f"{type(exc).__name__}")

    # Push to talk: the key, and whether the hook is really installed.
    key = str(load_settings().get("ptt_key") or "")
    hook = getattr(app, "hook_ok", None) if app is not None else None
    add("push to talk", hook, f"key: {key or 'none set'}")
    if hook is None and IS_WIN:
        lines.append("  (the hook had not tried yet when this ran)")

    # The window, the tray and the orb: what he sees.
    try:
        page = httpx.get(f"{API}/ultron", timeout=3).text
        add("window page", "<title>NOVA</title>" in page)
    except Exception as exc:  # noqa: BLE001
        add("window page", False, type(exc).__name__)
    try:
        import pystray  # noqa: F401

        add("tray", True)
    except Exception as exc:  # noqa: BLE001
        add("tray", False, type(exc).__name__)
    orb = Path(__file__).with_name("widget_orb")
    frames = sorted(orb.glob("*.webp")) if orb.is_dir() else []
    add("orb", bool(frames), f"{len(frames)} frames")
    # NOVA: where the orb actually lives. "in the taskbar" is the wanted answer; the
    # tray icon is the safe fallback; anything else means docking was never decided.
    add(
        "orb in taskbar",
        ORB_DOCK_NOTE.startswith("in the taskbar") or ORB_DOCK_NOTE.startswith("undocked"),
        ORB_DOCK_NOTE,
    )

    # Space and permission: the two ways an update fails that look like nothing happening.
    try:
        free = shutil.disk_usage(HOME_DIR).free / (1024**3)
        add("disk space", free > 2.0, f"{free:.1f} GB free")
    except Exception as exc:  # noqa: BLE001
        add("disk space", None, f"could not ask ({type(exc).__name__})")
    try:
        probe = HOME_DIR / "write-test.tmp"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        add("folder writable", True, str(HOME_DIR))
    except Exception as exc:  # noqa: BLE001 - a read-only folder blocks every update
        add("folder writable", False, f"{HOME_DIR}: {type(exc).__name__}")

    lines.append(f"desktop log: {HOME_DIR / 'desktop.log'}")
    lines.append(f"server log: {HOME_DIR / 'desktop-services.log'}")
    # NOVA: a "no" above is only useful with the lines that explain it, so the report
    # carries the tail of both logs. Bounded, because this gets sent to someone.
    for label, path in (
        ("last lines of the desktop log", HOME_DIR / "desktop.log"),
        ("last lines of the server log", HOME_DIR / "desktop-services.log"),
    ):
        try:
            text = path.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]
        except OSError:
            continue
        if text:
            lines.append("")
            lines.append(f"{label} ({path.name}):")
            lines.extend(text)
    return lines


def checks() -> int:
    """Quick self-check, no mic or tray. NOVA: callable, because the packaged app
    is a windowed binary with no __main__ of its own to run these from."""
    if True:
        assert (
            _WAKE_PREFIX.sub("", "Hey Ultron, what's the time?").strip()
            == "what's the time?"
        )
        assert (
            _WAKE_PREFIX.match(" He Ultron")
            and _WAKE_PREFIX.match("Altron.")
            and not _WAKE_PREFIX.match("Ultraviolet light")
        )
        assert _HALLUCINATION.match("Thank you.") and not _HALLUCINATION.match(
            "thank you for the help"
        )
        assert _STOP.match("stop") and not _STOP.match("stop the music")
        # NOVA: the tray and the orb are what he actually sees, and both are loaded
        # inside a function, so a package can be missing them and still pass every
        # other check. These three prove they are really inside this build.
        import tkinter  # noqa: F401 - the orb's window

        assert tkinter.TkVersion >= 8.6, "tkinter is too old to draw the orb"
        orb = Path(__file__).with_name("widget_orb")
        frames = sorted(orb.glob("*.webp")) if orb.is_dir() else []
        assert frames, f"the orb's frames are missing from this build ({orb})"
        print(f"orb: {len(frames)} frames in {orb}")
        try:  # the tray needs a desktop, which a build machine may not have
            import pystray  # noqa: F401

            print("tray: pystray ok")
        except Exception as exc:  # noqa: BLE001 - reported, not fatal here
            print(f"tray: pystray unavailable on this machine ({type(exc).__name__})")
        print(f"push to talk: hold {_DEFAULTS['ptt_key']}")
        # NOVA: the build runner has no microphone, so listing devices must not be
        # what fails a package. The checks above are the ones that matter.
        try:
            print("mic:", pick_mic(""), list_mics())
        except Exception as exc:  # noqa: BLE001 - a machine without audio is not a bad build
            print(f"mic: unavailable here ({type(exc).__name__})")
        print("desktop checks ok")
    return 0


if __name__ == "__main__":
    if "--check" in sys.argv:
        raise SystemExit(checks())
    if "--print-honorific" in sys.argv:
        # NOVA: proof, not a claim. Prints the value the prompts are built with, and
        # the exact sentence the voice process will speak with.
        from ultron.first_run import preferences_file
        print(f"preferences file: {preferences_file()}")
        print(f"honorific used:   {HONORIFIC}")
        print(f"voice prompt says: Address the user as '{HONORIFIC}'.")
        print(f"wake reply says:   Yes, {HONORIFIC}?")
        raise SystemExit(0)
    main()
