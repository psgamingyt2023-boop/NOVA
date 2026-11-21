# NOVA — Windows Desktop AI Assistant

NOVA is a native Windows desktop assistant built with Python and PySide6.

## Current implementation status

This repository is an active development build, not a finished release.

Implemented:
- Native PySide6 desktop shell with a floating orb.
- Tray-first startup; the full window stays hidden until opened.
- Windows global shortcut **Ctrl+Alt+Space** using RegisterHotKey, not a general keyboard hook.
- Optional per-user Windows sign-in startup setting.
- Background local file indexing and SQLite full-text search.
- Local extraction for TXT, Markdown, CSV, LOG, PDF, DOCX, PPTX and XLSX.
- Read-only duplicate detection using size filtering and streaming SHA-256.
- Claude/Gemini chat adapters, prompt routing, and recent conversation context.
- AI requests disabled by default; session opt-in and confirmation for each request.
- Windows CI pipeline for tests, portable app build and per-user installer.

Still to do:
- “Hey NOVA” wake-word detection and speech recognition/TTS.
- Windows PC automation and screen understanding.
- Natural-language file actions and safe duplicate management.
- Code signing and target-Dynabook performance validation.

See [docs/ROADMAP.md](docs/ROADMAP.md) for the detailed roadmap.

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

## File intelligence

Open the **File intelligence** tab, choose a folder, and select **Index folder**. Indexing runs in the background and can be stopped between files. Search the resulting local SQLite index in the same tab, or run **Find duplicates** to compare same-size candidates by SHA-256. Double-click a file result to open it.

The indexer reads source files only; it does not move, rename, or delete them. PDF/DOCX/PPTX/XLSX extraction is bundled in the Windows build. For a source run, install the optional parsers:

```powershell
pip install -r requirements-content.txt
```

## Optional AI chat setup

AI chat is disabled until you configure a provider key. Do not share API keys with anyone or commit them to Git.

For an installed Windows copy, create this file:

`%APPDATA%\NOVA\.env`

For running from source, you can instead create a `.env` file beside `main.py`. Use the variable names in `.env.example` and add only the provider key you intend to use. NOVA reads the keys locally; it does not send a request until you enable AI in the Assistant tab and confirm that individual message.

The providers may charge for API usage. Check current pricing and get permission from the account holder before configuring a paid key. The default router sends coding/deep-reasoning prompts to Claude and everyday prompts to Gemini. If only one provider key is configured, NOVA uses that available provider.

## Build executable (Windows)

```powershell
pip install -r requirements-build.txt
pyinstaller NOVA.spec
```

Output: `dist\NOVA\NOVA.exe`.

GitHub Actions runs tests, builds the Windows app, and creates a per-user installer on pushes and pull requests. Download the `NOVA-Setup-x64` artifact from a successful workflow run. The installer is unsigned and must be tested on the target Dynabook before it is treated as a release.

## Security and privacy

- File scanning, indexing, and duplicate detection do not modify source files.
- Document parsing is local; document contents are not automatically sent to AI.
- Do not commit `.env` or provider credentials.
- AI requests require a local key, session opt-in, and per-message confirmation.
- Destructive file actions and system changes are not implemented yet; they will require explicit confirmation.
