# NOVA: changed from Open Ultron by Poorav Solanki, 27 December 2026.
# -*- mode: python ; coding: utf-8 -*-
"""The app he double-clicks: tray icon, orb, voice, no console window.

Built windowed (console=False below), which is what makes Windows allocate no
console at all for it. Everything it needs at run time is collected here, because
the tray, the wake word and the speech backends are all loaded dynamically and a
static analysis cannot see them.
"""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

ROOT = Path(SPECPATH).parent  # noqa: F821 - SPECPATH is PyInstaller's
SRC = ROOT / "src"

datas = collect_data_files("ultron")  # widget_orb frames, configs, prompts
for _pkg in ("openwakeword", "faster_whisper", "edge_tts"):
    try:
        datas += collect_data_files(_pkg)
    except Exception:  # not installed: the app says so at run time
        pass

binaries = []
for _pkg in ("ctranslate2", "av", "onnxruntime"):
    try:
        binaries += collect_dynamic_libs(_pkg)
    except Exception:
        pass

hidden = (
    collect_submodules("ultron")
    + [
        "tkinter",
        "tkinter.ttk",
        "pystray._win32",
        "PIL._tkinter_finder",
        "sounddevice",
        "edge_tts",
        "faster_whisper",
        "ctranslate2",
        "av",
        "onnxruntime",
        "openwakeword",
        "openwakeword.utils",
        "httpx",
        "numpy",
        "openpyxl",
        "scipy.signal",
    ]
)

a = Analysis(  # noqa: F821
    [str(ROOT / "backend" / "nova_desktop.py")],
    pathex=[str(SRC)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=["PySide6", "PyQt5", "PyQt6", "matplotlib", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="NOVA",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # the whole point: no console window, ever
    disable_windowed_traceback=False,
    icon=None,
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="NOVA",
)
