from PyInstaller.utils.hooks import collect_all, collect_submodules
from pathlib import Path

datas = [
    ("app/assets/nova_logo.svg", "app/assets"),
    ("app/assets/nova_icon.svg", "app/assets"),
    ("app/assets/nova.ico", "app/assets"),
    *[(f"app/assets/nova-{size}.png", "app/assets")
      for size in (16, 24, 32, 48, 64, 128, 256, 512)],
    ("THIRD_PARTY_NOTICES.md", "."),
    ("docs/persona.md", "docs"),
]
voice_asset_dir = Path("app/assets/voices")
if voice_asset_dir.is_dir():
    datas.extend((str(item), "app/assets/voices") for item in voice_asset_dir.iterdir() if item.is_file())
binaries = []
hiddenimports = collect_submodules("PySide6") + collect_submodules("keyring.backends")

# These packages are imported lazily by the local document parser.
for package in ("fitz", "docx", "pptx", "openpyxl", "vosk", "sounddevice", "pyttsx3", "piper_tts", "onnxruntime", "psutil", "pyautogui", "pywinauto", "uiautomation", "PIL", "keyring", "winsdk"):
    package_datas, package_binaries, package_hiddenimports = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hiddenimports

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["torch", "tensorflow", "jupyter"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="NOVA",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon="app/assets/nova.ico",
)
coll = COLLECT(
    exe, a.binaries, a.datas,
    strip=False,
    upx=True,
    name="NOVA",
)
