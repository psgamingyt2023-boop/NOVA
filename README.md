# NOVA — Windows Desktop AI Assistant

NOVA is a native Windows desktop assistant built with Python and PySide6.

## Current implementation status

This repository is an active foundation, not a finished assistant.

Implemented:
- Native PySide6 desktop shell.
- Floating orb with an entrance animation.
- Tray-first lifecycle: NOVA starts hidden in the tray by default.
- Tray menu actions to open the app, show the orb, hide NOVA, or exit.
- Generated tray icon (no external image dependency).
- Incremental, read-only file metadata scanner.

Not yet implemented:
- Actual Hey NOVA wake-word detection and speech recognition/TTS.
- Live Claude/Gemini requests and intelligent model routing.
- PC automation and screen understanding.
- Full-text document indexing and natural-language file operations.
- Windows installer, signing, and target-device performance validation.

No paid AI API calls are made by the current foundation.

## Requirements

- Windows 10/11, 64-bit
- Python 3.11 or 3.12

## Run from source

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

NOVA starts in the system tray. Use the tray menu to open the main window or show the orb. Use `python main.py --show` to open the main window immediately.

## Build executable (Windows)

```powershell
pip install -r requirements-build.txt
pyinstaller NOVA.spec
```

Output: `dist\NOVA\NOVA.exe`.

A GitHub Actions workflow builds and tests the Windows executable on pushes and pull requests. A proper installer will follow after the executable has been tested on the target Dynabook.

## Security and privacy

- The current file scanner reads metadata only and does not modify files.
- Do not commit `.env` or provider credentials.
- Provider API use must be explicitly configured and may incur charges.
- File-content indexing, uploads, destructive file actions, and system changes will require clear permission boundaries before implementation.
