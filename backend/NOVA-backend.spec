# NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
# -*- mode: python ; coding: utf-8 -*-
"""Freeze the NOVA backend into a folder the installer can carry.

The result is a directory holding nova-server(.exe) and everything it needs, so the
installed app never needs Python, uv or git on the machine, and it always runs the
tree this release was built from.
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent          # the repo root
SRC = ROOT / "src"

datas = collect_data_files("ultron")
# The configs the server reads at runtime (prompts, languages, defaults).
configs = ROOT / "configs"
if configs.is_dir():
    datas += [(str(p), str(p.relative_to(ROOT))) for p in configs.rglob("*") if p.is_file()]
# The built UI, when the release build has one.
static = SRC / "ultron" / "server" / "static"
if static.is_dir():
    datas += [(str(p), str(p.relative_to(SRC / "ultron"))) for p in static.rglob("*") if p.is_file()]

# Modules the backend imports inside functions, so a static analysis cannot see
# them. Without this the frozen backend starts and then fails the moment it tries
# to speak (edge_tts) or read the screen. Only the ones actually installed in the
# build environment are added, so an optional extra that is absent stays absent.
_LAZY_CANDIDATES = """
PIL PyPDF2 av ctranslate2 anthropic click comtypes croniter cryptography ddgs docx edge_tts fastapi
faster_whisper google_auth_oauthlib googleapiclient httpx huggingface_hub icalendar
kokoro litellm mss numpy onnxruntime openai openpyxl openjarvis_rust packaging pdfplumber
playwright psutil pystray recurring_ical_events requests rich scipy sounddevice
soundfile starlette tiktoken tokenizers tomli tomlkit uiautomation uvicorn yaml
""".split()

import importlib.util


def _installed(names):
    out = []
    for name in names:
        try:
            if importlib.util.find_spec(name) is not None:
                out.append(name)
        except (ImportError, ValueError):
            continue
    return out


hidden = (
    _installed(_LAZY_CANDIDATES)
    # NOVA: ultron.speech loads its backends with importlib, so nothing in the
    # source names them and PyInstaller leaves them out. Without these the
    # packaged server has no speech backend at all and every microphone request
    # answers "Speech backend not configured" - which is exactly what he hit.
    + collect_submodules("ultron.speech")
    + collect_submodules("ultron.core")
    + collect_submodules("ultron.server")
    + collect_submodules("ultron.cli")
    + collect_submodules("ultron.tools")
    + collect_submodules("uvicorn")
    + [
        "uvicorn.logging",
        "uvicorn.loops.auto",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan.on",
        "fastapi",
        "pydantic",
    ]
)

# NOVA: faster-whisper is only useful if CTranslate2's and PyAV's own shared
# libraries travel with it. PyInstaller sees the Python modules but not the DLLs
# they load at run time, and a package missing them imports the module fine and
# then fails on the first word he says. Collecting them is what makes voice input
# real in the installed app rather than only in a development checkout.
from PyInstaller.utils.hooks import collect_dynamic_libs  # noqa: E402

_binaries = []
for _pkg in ("ctranslate2", "av", "onnxruntime"):
    try:
        _binaries += collect_dynamic_libs(_pkg)
    except Exception:  # not installed, or nothing to collect
        pass

a = Analysis(
    [str(ROOT / "backend" / "nova_server.py")],
    pathex=[str(SRC)],
    binaries=_binaries,
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "PySide6", "PyQt5", "PyQt6", "matplotlib", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="nova-server",
    debug=False,
    strip=False,
    upx=False,
    console=True,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="nova-backend",
)
