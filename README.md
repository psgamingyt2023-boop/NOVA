# NOVA — Windows Desktop AI Assistant

NOVA is a native Windows desktop assistant built with Python and PySide6. This repository begins with the desktop shell, animated floating orb, system tray lifecycle, and safe read-only file inventory primitives.

## Current status
This is an initial foundation, not a completed assistant. Production wake-word detection, speech recognition/TTS, live Claude/Gemini tool calling, full Windows automation, and a signed installer remain to be implemented and tested on the target Dynabook.

## Requirements
Windows 10/11 64-bit; Python 3.11 or 3.12.

## Run
```powershell
py -3.12 -m venv .venv
.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

## Build executable (on Windows)
```powershell
pip install -r requirements-build.txt
pyinstaller NOVA.spec
```
Output: `dist\\NOVA\\NOVA.exe`. A proper installer will be added after testing this executable on the Dynabook.

Copy `.env.example` to `.env` for API keys. Never commit `.env` or expose provider credentials.