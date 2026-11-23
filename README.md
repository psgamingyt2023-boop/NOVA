# NOVA — Windows Desktop AI Assistant

> **Product direction update (23 Nov 2026):** NOVA is moving to a cloud-first autonomous-agent architecture. The target is a lightweight Windows companion connected to a hosted NOVA orchestrator, with isolated cloud workspaces for coding and document generation. The current repository does **not** yet contain the deployed cloud service, autonomous coding loop, full browser agent, or PPTX/DOCX/XLSX artifact factory. The existing desktop build is an early foundation, not the finished assistant. See [the cloud architecture](docs/CLOUD_AGENT_ARCHITECTURE.md) and [roadmap](docs/ROADMAP.md). A cloud service will require authorised hosting and model access; provider costs must be visible and approved.

NOVA is a native Windows desktop assistant built with Python and PySide6.

## Current implementation status

This is an active development build. A successful CI installer is not yet a hardware-verified release.

Implemented in the repository:
- Native PySide6 desktop shell, floating orb, system-tray controls and quiet tray-first launch.
- Windows global shortcut Ctrl+Alt+Space and optional per-user sign-in startup.
- Orb click opens the main window; hidden orb animation stops while hidden.
- Claude/Gemini chat routing, recent conversation context, local .env credentials, explicit session opt-in and confirmation before each network request.
- Incremental local file indexing with SQLite full-text search and TXT, Markdown, CSV, LOG, PDF, DOCX, PPTX and XLSX extraction.
- Read-only duplicate detection with size grouping, disk-backed inventory and streaming SHA-256 reads.
- Safe allowlisted launch of selected Windows apps and known folders; no arbitrary model-generated shell execution.
- Explicit desktop automation foundation: open HTTP(S) websites, inspect/focus visible windows, capture a user-requested local screenshot, type reviewed text, send an approved shortcut, and click a confirmed screen coordinate. Uses PyAutoGUI and Windows UI Automation; keyboard/mouse actions require confirmation.
- On-demand, read-only system and battery diagnostics (where Windows exposes the information).
- Optional local speech output using an installed female Windows SAPI voice when available; female selection now reports an error rather than silently falling back to a different voice.
- Persisted female voice preference and spoken-reply setting (spoken replies default on).
- Voice command “NOVA stop” / “stop NOVA” is recognised outside the normal wake-command window; a Stop button also suppresses the result of an in-flight AI request.
- AI-directed, bounded desktop task plans for allowlisted app/folder opening, visible-window listing and exact-title window focus; NOVA previews every plan and requires approval before execution.
- Cooperative agent execution in a background worker, with a Stop task control/voice stop and a fail-closed 2-second Windows idle gate before each action. It pauses between steps while the user is active; an action already in progress may finish.
- Optional offline “Hey NOVA” wake phrase using Vosk and microphone input; microphone listening is off by default and audio is not uploaded by this feature.
- Windows CI workflow for tests, PyInstaller packaging and Inno Setup installer generation.

## NOVA Core architecture

NOVA is the single assistant and orchestration layer. It classifies requests, handles small deterministic requests locally, owns task planning and permissions, validates specialist output, and presents one consistent identity. Optional model APIs are replaceable reasoning engines behind NOVA—not separate assistants that control the desktop. Proprietary model weights and private system prompts cannot be merged or copied; NOVA combines accessible capabilities through its own shared orchestration layer.

The first NOVA Core layer is now in place:
- Local-first greetings, thanks and capability help without a network call.
- A central orchestration entry point for general reasoning and bounded task planning.
- Specialist output is treated as untrusted advice; it cannot report an action as completed or grant itself tool permissions.
- One NOVA voice in the UI; provider identity is not presented as a separate assistant.
- A conservative command policy permits only exact read-only diagnostics (`whoami`, `hostname`, `systeminfo`, `ipconfig`, `ipconfig /all`, `tasklist`, `driverquery`). Each maps to fixed executable arguments and runs with `shell=False`, a 20-second timeout and bounded output. Raw shell text, chaining, redirection and destructive commands are blocked.

This is an architectural foundation, not a claim that NOVA has a fully independent frontier-scale model or can merge proprietary model internals. Local open-weight models can be evaluated separately against the laptop's actual memory and performance limits.

## Voice setup

Voice is optional and disabled by default. In the Voice tab:
1. Download and extract a compatible English Vosk model from the official Vosk model list: https://alphacephei.com/vosk/models
2. Select the extracted model folder in NOVA.
3. Enable offline “Hey NOVA” listening only when you want the microphone active.
4. Enable spoken replies and choose Female voice (best available) to let NOVA select a matching installed Windows SAPI voice when one is available.

The female selection is best-effort: available voices depend on Windows language/voice packs installed on the device. It cannot use or clone ChatGPT's in-app voice. Vosk recognition quality for Hinglish depends on the selected model; a standard English model may not understand every Hindi-English phrase. No Vosk model is bundled, so the installer remains smaller and the user chooses the model.

## Requirements

- Windows 10/11, 64-bit
- Python 3.11 or 3.12 for source development

## Run from source

    py -3.12 -m venv .venv
    .venv\Scripts\Activate.ps1
    python -m pip install --upgrade pip
    pip install -r requirements.txt
    python main.py

NOVA starts in the system tray. Use the tray menu to open the main window or show the orb. Use python main.py --show to open the main window immediately.

For optional document parsers and voice features when running from source:

    pip install -r requirements-content.txt
    pip install -r requirements-voice.txt
pip install -r requirements-automation.txt

## File intelligence

Open File intelligence, choose a folder, and select Index folder. Indexing runs in the background and can be stopped between files. Search the local SQLite index by filename or extracted document text; type “show PDFs”, “show DOCX”, “show PPTX”, or “show XLSX” to list indexed files of that type. Select Find duplicates to compare same-size candidates by SHA-256. Double-click a result to open it.

The indexer and duplicate scanner do not move, rename, or delete source files. Large files above the extraction limit are still indexed by metadata but their contents are not extracted. A completed scan can take time depending on disk speed and folder size.

## Windows tools

The PC tools tab can open an explicit allowlist of common Windows apps and known folders. Diagnostics run only when requested and are read-only. NOVA does not execute arbitrary commands generated by an AI model. The task planner can run only the exact read-only diagnostic allowlist above, using fixed argument arrays rather than a shell. Destructive commands, command chaining, redirection, arbitrary PowerShell, file deletion/moving/overwriting, software installation and system-setting changes remain blocked or unimplemented. File deletion, moving, overwriting, software installation, browser form submission and system-setting changes are not implemented as automatic actions; future support must use clear confirmations and narrowly scoped permissions.


## Long-term memory

NOVA stores user-approved memories in a local SQLite database under its per-user application data folder:
- Explicit commands such as `remember that I prefer concise answers` save a memory locally.
- With memory suggestions enabled, simple conversational patterns such as dreams, goals and preferences can trigger a confirmation prompt. Casual conversation is never silently saved.
- Say `show memories` or `what do you remember` to open the Memory tab. Select an entry and choose Forget selected, or use `forget all memories` after confirmation.
- Memory suggestions can be disabled in the Memory tab.
- Passwords, API keys, financial identifiers and several sensitive personal-data categories are rejected by the local memory filter.
- Relevant saved memories are included in a cloud AI request only after the normal per-request confirmation, which explicitly mentions them. Local files are not scanned into memory.
- Recall currently uses local keyword and topic-category matching, not embeddings. The candidate detector covers a limited set of phrasing patterns and will improve over time.

## Optional AI chat setup

AI chat is disabled until you configure a provider key. Do not share API keys with anyone or commit them to Git.

For an installed Windows copy, create:

    %APPDATA%\NOVA\.env

For running from source, create .env beside main.py. Use the variable names in .env.example. NOVA reads keys locally and sends no request until you enable AI in the Assistant tab and confirm that individual message. Local files and microphone audio are not automatically attached.

Providers may charge for API usage. Check current pricing and get permission from the account holder before configuring a paid key. The router prefers Claude for coding/deep-reasoning prompts and Gemini for everyday prompts. If only one provider is configured, NOVA uses that available provider.

## Build executable (Windows)

    pip install -r requirements-build.txt
    pyinstaller NOVA.spec

Output: dist\NOVA\NOVA.exe.

GitHub Actions runs tests, builds the Windows app and creates a per-user installer. Download the NOVA-Setup-x64 artifact from a successful workflow run. The installer is unsigned. It must be installed and tested on the target Dynabook Portégé X30L-J before being treated as release-ready.

## Privacy and safety

- Voice listening is opt-in, visibly indicated in the Voice tab, and local-only; no microphone audio is sent to cloud providers by the wake listener.
- Local file parsing and indexing do not send document contents to AI.
- AI requests require a locally configured key, session opt-in and per-message confirmation; provider charges may apply.
- Credentials stay in a local .env file and must never be committed.
- File indexing and duplicate detection are read-only.
- PC actions are allowlisted. No arbitrary shell commands are executed from AI-generated text.
- Destructive or system-changing actions require explicit confirmation before any future implementation can perform them.

## Known limitations before release

- The wake detector needs a separately downloaded Vosk model; recognition quality and wake-word false-positive rate need testing on the target microphone.
- Female speech depends on an installed Windows female voice. Hinglish voice recognition varies by model and language pack.
- The current local voice layer is a foundation, not a complete conversational voice loop: non-local voice requests are placed in the chat box for review before sending.
- A general-purpose autonomous computer-use/coding agent is not implemented yet. The current AI planner is deliberately limited to allowlisted app/folder opening, listing visible windows and focusing an exact window title supplied by the user. It cannot click around arbitrary apps, type arbitrary content, inspect screenshots with AI, browse forms, install software, modify system settings, or build applications autonomously. Stop prevents further planned steps but cannot terminate an in-flight provider HTTP request or interrupt an individual action already in progress. Browser DOM automation, iterative coding/testing/building, safe package installation and natural-language file move/copy/delete workflows remain future work.
- Real idle CPU/RAM, startup latency, battery impact, large-folder performance and installer/uninstaller behaviour must be measured on the actual Dynabook.
- Code signing is not configured.

See docs/ROADMAP.md for release acceptance checks.

### Agent execution foundation

NOVA now includes a constrained AI planner (`app/agent/planner.py`), a narrow registered action set (`app/agent/actions.py`), background workers and a structured executor. The AI returns JSON plans that are strictly validated; local policy assigns approval requirements and rejects unknown actions, unapproved targets and malformed arguments. The user reviews the exact actions and arguments before execution. The executor checks the stop and Windows idle gates between steps. Supported AI-planned actions are intentionally limited to opening allowlisted apps/folders, listing visible windows and focusing an exact title explicitly named by the user. No arbitrary shell or script executor is exposed.

### Android device diagnostics

The read-only ADB helper in `app/platform/android_device.py` can enumerate attached devices and read model, manufacturer, Android release, SDK, build fingerprint and security patch properties. It uses fixed ADB argument lists and refuses unauthorized devices. It does not run arbitrary shell text or perform firmware/update operations. A future update workflow must verify the exact device variant and official package, back up user data, and obtain explicit approval before any change.


## No-key local AI and offline voice

NOVA can use a local Ollama model without an API key. Install the official Ollama
Windows application, then download the default model once:

```powershell
ollama pull qwen2.5:3b
```

Keep Ollama running in the background. NOVA checks its local endpoint at
`127.0.0.1:11434` and prefers this local model. Claude and Gemini remain optional
cloud engines; they are not contacted unless configured and explicitly approved.
The local model download uses disk space and inference speed depends on the PC.

For offline voice, open NOVA's Voice tab and choose **Download free offline voice
model**. NOVA downloads the small Apache-2.0 Vosk English model from Alpha Cephei
(about 40 MB), installs it in the user's NOVA data folder, and then lets the user
enable microphone listening. Wake-word detection and speech recognition run
locally; audio is not uploaded. The speech model is English, so Hinglish and
Indian-accent recognition may be imperfect. Local Windows speech output uses an
installed female voice when available, otherwise the Windows default voice.

References:
- Ollama for Windows: https://ollama.com/download/windows
- Vosk model list and licenses: https://alphacephei.com/vosk/models


### Guided Ollama setup inside NOVA

The Assistant tab includes an **Install Ollama (free)** link and a
**Download NOVA's free local AI model** action. Install Ollama from its official
Windows download page and open it once; then use the model button in NOVA.
NOVA runs only the fixed command `ollama pull qwen2.5:3b` (no shell, no
user-generated command text), shows the CLI output, and verifies the model via
the local Ollama API. The model is a one-time download of roughly a couple of GB.
It is not bundled into the installer. Model inference stays on the PC.
