from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = [("app/assets/nova_logo.svg", "app/assets")]
binaries = []
hiddenimports = collect_submodules("PySide6") + collect_submodules("keyring.backends")

# These packages are imported lazily by the local document parser.
for package in ("fitz", "docx", "pptx", "openpyxl", "vosk", "sounddevice", "pyttsx3", "psutil", "pyautogui", "pywinauto", "PIL", "keyring"):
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
)
coll = COLLECT(
    exe, a.binaries, a.datas,
    strip=False,
    upx=True,
    name="NOVA",
)
