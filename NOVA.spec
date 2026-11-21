from PyInstaller.utils.hooks import collect_submodules
hiddenimports = collect_submodules("PySide6")
a = Analysis(["main.py"], pathex=[], binaries=[], datas=[],
             hiddenimports=hiddenimports, hookspath=[], hooksconfig={},
             runtime_hooks=[], excludes=["torch", "tensorflow", "jupyter"],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="NOVA",
          debug=False, bootloader_ignore_signals=False, strip=False,
          upx=True, console=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=True, name="NOVA")
