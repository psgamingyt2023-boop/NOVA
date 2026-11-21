# NOVA development roadmap

This roadmap tracks the path from the current desktop foundation to a tested Windows assistant.

## Phase 1 — Desktop foundation and local file intelligence

Status: desktop and file-intelligence foundation implemented; AI chat/provider adapters added; automated Windows validation is running.

- [x] Native PySide6 window and dark desktop shell.
- [x] Tray-first launch; main window stays hidden until opened.
- [x] Floating orb entrance animation; animation timer stops while hidden.
- [x] Tray menu and explicit per-user Windows startup toggle.
- [x] Incremental read-only file scanner.
- [x] Background SQLite indexing and full-text search.
- [x] Local TXT/Markdown/CSV/LOG extraction.
- [x] Optional PDF/DOCX/PPTX/XLSX extraction.
- [x] Background duplicate scan using size filtering and streaming SHA-256.
- [x] Windows CI, portable build, and per-user installer pipeline.

## Phase 2 — Voice and activation

- [x] Global keyboard shortcut Ctrl+Alt+Space using Windows RegisterHotKey (no general keyboard hook).
- [ ] “Hey NOVA” wake phrase with a lightweight local detector.
- [ ] Microphone permission and visible listening state.
- [ ] Speech-to-text and text-to-speech with Hinglish support.
- [ ] Orb states for idle, listening, thinking, speaking, and errors.
- [ ] No always-on cloud audio streaming; wake detection stays local.

## Phase 3 — Claude + Gemini intelligence

- [x] Claude and Gemini provider adapters with timeouts and clear errors.
- [x] Router: coding/deep reasoning to Claude; everyday requests to Gemini, with configured-provider fallback.
- [x] Conversation context for recent messages.
- [x] API keys loaded from a local per-user .env file and excluded from Git.
- [x] Paid requests disabled by default; session opt-in and per-request confirmation.
- [x] Show which provider responded and warn about possible charges.

## Phase 4 — Windows assistance

- [ ] Allowlisted app launching and safe file/folder opening.
- [ ] Read-only system diagnostics and battery/device information.
- [ ] Browser assistance with confirmation before submitting forms or purchases.
- [ ] Screen understanding only when explicitly requested.
- [ ] Confirm before deleting, moving, overwriting, installing, or changing system settings.
- [ ] No unrestricted shell execution from model-generated text.

## Phase 5 — Release quality

- [ ] Test the installer on the target Dynabook Portégé X30L-J.
- [ ] Measure idle CPU/RAM, startup time, and scan responsiveness on real hardware.
- [ ] Verify cancellation, restart recovery, and large-folder behaviour.
- [ ] Fix UI issues and package-size/performance regressions.
- [ ] Produce a versioned installer; code signing is a separate optional step.

## Release acceptance checks

- Starts quietly in the tray and can be opened from the tray/Start Menu.
- Orb appears only when activated and can open the main window.
- File indexing/search and duplicate detection do not modify source files.
- Large scans run in the background and can be cancelled.
- AI calls are opt-in and never use paid keys unexpectedly.
- Destructive/system-changing actions require clear confirmation.
- App is tested on the target Windows laptop before being called release-ready.
