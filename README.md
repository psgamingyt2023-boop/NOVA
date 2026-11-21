# NOVA — Windows Desktop AI Assistant

NOVA is a native Windows desktop assistant built with Python and PySide6.

## Current implementation status

This repository is an active foundation, not a finished assistant.

Implemented:
- Native PySide6 desktop shell.
- Floating orb with an entrance animation; its animation timer stops while hidden.
- Tray-first lifecycle: NOVA starts hidden in the system tray by default.
- Tray actions to open the app, show the orb, hide NOVA, or exit.
- Explicit opt-in Windows sign-in startup toggle in the tray menu (per-user registry entry).
- Clicking the floating orb opens the full NOVA window.
- Generated tray icon (no external image dependency).
- Incremental, read-only file metadata scanner.
- Optional local SQLite file index with incremental updates and full-text search.
- Interactive background indexing and local search tab in the desktop app.
- Optional local extraction for TXT, Markdown, CSV, LOG, PDF, DOCX, PPTX and XLSX.
- Read-only duplicate detection that filters by size before streaming SHA-256 hashes.
- Background folder indexing and duplicate scans in the desktop File intelligence tab, with stop controls.

Not yet implemented:
- Actual “Hey NOVA” wake-word detection and speech recognition/TTS.
- Live Claude/Gemini requests and intelligent model routing.
- PC automation and screen understanding.
- Natural-language file actions and duplicate management.
- Installer build pipeline; code signing and target-device performance validation are still pending.

No paid AI API calls are made by the current foundation.

See [docs/ROADMAP.md](docs/ROADMAP.md) for implementation status and release acceptance checks.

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

## Optional document-content indexing

Install the optional parsers only if you want local document-content extraction:

```powershell
pip install -r requirements-content.txt
```

Open the **File intelligence** tab, choose a folder, and select **Index folder**. Indexing runs in the background and can be stopped between files. Search the resulting local SQLite index in the same tab, or run **Find duplicates** to compare same-size candidates by SHA-256; double-click a file result to open it. The indexer reads source files only; it does not move, rename, or delete them. PDF/DOCX/PPTX/XLSX parsing requires the optional dependencies above. Keep the SQLite database outside the folder being indexed.

## Build executable (Windows)

```powershell
pip install -r requirements-build.txt
pyinstaller NOVA.spec
```

Output: `dist\NOVA\NOVA.exe`.

GitHub Actions runs tests, builds the Windows app, and creates a per-user installer on pushes and pull requests. Download the `NOVA-Setup-x64` artifact from a successful workflow run. The installer is currently unsigned and must be tested on the target Dynabook before it is treated as a release.

## Security and privacy

- The scanner and indexer do not modify source files.
- Document parsing is local; the Windows build bundles PDF/DOCX/PPTX/XLSX parsers. No document content is sent to a network service by these modules.
- Do not commit `.env` or provider credentials.
- Provider API use must be explicitly configured and may incur charges.
- Destructive file actions and system changes will require explicit confirmation before implementation.
