# NOVA — Windows Desktop AI Assistant

> **Desktop build status (8 Dec 2026):** NOVA now has a Windows installer, a PySide6 desktop shell, local file intelligence, allowlisted Windows actions, optional offline Vosk wake listening, selectable installed Windows SAPI voices, approval-gated desktop task execution, and an iterative coding-generation/structured-validation loop. The coding loop can make up to eight repair passes for structured-output validation failures; it does not run generated code, compile arbitrary projects, or verify app behavior. The cloud service and worker are not deployed, and there is no general-purpose browser agent or isolated coding sandbox. Treat this as an active preview until it has been installed and tested on the target laptop. See [the cloud architecture](docs/CLOUD_AGENT_ARCHITECTURE.md) and [roadmap](docs/ROADMAP.md). Any hosted inference or compute costs must be visible and authorised.

NOVA is a native Windows desktop assistant built with Python and PySide6.

## The first screen

NOVA opens on Overview, and Overview answers four questions without a click: what
it is doing right now and which model is answering, what is still open from
before, the last thing it did for you (read straight out of the audit log), and
where to start. Each of those has a line to show when it has nothing to say, so
the first screen is never a greeting in an empty card. Every list in the app
carries the same kind of line while it is empty, so a blank panel is never
mistaken for a broken one.


## Coding depth

The coding harness maps the project's symbols and calls before it edits, shows a
plan with the files, the impact and the expected test outcome, reviews its own
diff for what a green suite misses, and remembers what this repo already refused.
See [docs/CODING_DEPTH.md](docs/CODING_DEPTH.md).

## Build an app from a sentence

Say what you want. NOVA shows the plan first: the stack, the files, the command
that starts it, and how it will be checked. Then it writes a real folder, installs
dependencies into that folder's own environment, starts it, and checks that
something actually rendered. If it fails it fixes and checks again, three rounds,
then says what is still broken. A desktop window comes back "unverified" because a
window needs a screen, and a plan that needs a paid service is refused with the
reason. Stop kills the running app process. See [docs/APP_BUILDING.md](docs/APP_BUILDING.md).

## Virus scan and the second opinion

NOVA drives the Windows Defender already on the PC: quick and full scans, threat
list, history, in plain words, and it says so plainly when Defender is off or
another antivirus has taken over. It also checks what Defender does not: start-up
entries, recently created scheduled tasks, executables and scripts changed lately
with signature status, new browser extensions, unusual listeners, hosts-file edits.
It reports, and removes only a file you confirm, into a reversible quarantine. This
is not an antivirus of its own. See [docs/PC_SCAN.md](docs/PC_SCAN.md).

## A self-test you can run yourself

One button opens Notepad, types a line, reads the window back, captures the screen
and closes Notepad without saving, then reports every step green or the exact call
that failed with the Windows error. About ten seconds, and it is the first thing to
run after installing. See [docs/SELF_TEST.md](docs/SELF_TEST.md).

## The check panel repairs itself

A broken config is rebuilt from defaults while keeping every working value, a
corrupt memory file is set aside and rebuilt with whatever could be recovered, a
rejected key falls through to the next provider with each error named, the
microphone is reopened and the exact Windows privacy setting named if that is the
block, and the wake model is fetched or the fallback listener switched on. Rows go
green without a click. What cannot be repaired becomes one diagnostic report file
with the version, OS build, check results and last errors with credentials
scrubbed. See [docs/SELF_REPAIR.md](docs/SELF_REPAIR.md).

## Personal memory

NOVA keeps a structured, local record of people, preferences, what you are
working on and notable days, and shows you every row of it in the Memory tab.
Family, health and money details are marked private and never enter an ordinary
prompt; only relevant facts are retrieved, never the whole store. Deletion is a
real delete. See [docs/PERSONAL_MEMORY.md](docs/PERSONAL_MEMORY.md).

## Download and install (Windows)

Builds are produced by GitHub Actions on `windows-latest` with Python 3.12, only
after the full test suite passes. Open the repository's **Releases** page, take the
newest `v*` release, download `NOVA-Setup-x64.exe` and run it. It installs for the
current user and needs no administrator password.

**Windows SmartScreen will warn once.** The installer is not code-signed, because
signing needs a paid certificate authority certificate (roughly 200-400 USD a year
for an OV certificate, more for EV). Click **More info**, then **Run anyway**. That
is the honest path until a certificate is bought; a self-signed certificate would
not remove the warning, so NOVA does not pretend one does.

### Signing, when there is a certificate

The workflow signs the installer with `signtool` **only when two repository secrets
exist**. Until then it prints a warning and publishes the unsigned build.

| Secret | What it holds |
| --- | --- |
| `WINDOWS_SIGNING_PFX_BASE64` | the `.pfx` file, base64-encoded: `base64 -w0 certificate.pfx` |
| `WINDOWS_SIGNING_PFX_PASSWORD` | the password for that `.pfx` |

The certificate is decoded on the runner, used, and deleted in the same job. It is
never written into the repository.


## Offline local AI brain

NOVA's primary chat engine is now **Qwen 3.5 4B through Ollama**, running on the Windows PC. It does not need a Gemini, OpenAI, or Anthropic API key, and local inference does not require Google sign-in. Optional cloud providers remain fallback routes only when configured by the owner.

One-time setup:
1. Install the free [Ollama for Windows](https://ollama.com/download/windows) app and open it.
2. In NOVA, choose **Download NOVA's Qwen 3.5 4B brain**. The model download is approximately 3.3–4.0 GB and needs an internet connection.
3. Once downloaded, NOVA routes normal chat to the local model first. The model can then respond without an internet connection.

The Qwen model is not embedded in the NOVA installer; Ollama manages its download and local runtime. Local response speed and quality depend on the target PC. The 4B model is a practical fit for mid-range memory, not a claim of parity with large hosted models. NOVA's existing bounded task planner and approval gates remain responsible for desktop actions; the language model is not given unrestricted shell access.

## Current implementation status

This is an active development build. A successful CI installer is not yet a hardware-verified release.

Implemented in the repository:
- Native PySide6 desktop shell, floating orb, system-tray controls and quiet tray-first launch.
- Windows global shortcut Ctrl+Alt+Space and optional per-user sign-in startup.
- Orb click opens the main window; hidden orb animation stops while hidden.
- Local-first Qwen 3.5 4B chat through Ollama, with optional configured cloud-provider fallback and recent conversation context.
- Incremental local file indexing with SQLite full-text search and TXT, Markdown, CSV, LOG, PDF, DOCX, PPTX and XLSX extraction.
- Read-only duplicate detection with size grouping, disk-backed inventory and streaming SHA-256 reads.
- Safe allowlisted launch of selected Windows apps and known folders; no arbitrary model-generated shell execution.
- Explicit desktop automation foundation: open HTTP(S) websites, inspect/focus visible windows, capture a user-requested local screenshot, type reviewed text, send an approved shortcut, and click a confirmed screen coordinate. Uses PyAutoGUI and Windows UI Automation; keyboard/mouse actions require confirmation.
- On-demand, read-only system and battery diagnostics (where Windows exposes the information).
- Optional local speech output using an installed Windows SAPI voice, with JARVIS defaulting to the best matching installed male voice when available; users can also choose a female voice or Windows default.
- Persisted voice preference and spoken-reply setting (spoken replies default on).
- Voice command “NOVA stop” / “stop NOVA” is recognised outside the normal wake-command window; a Stop button also suppresses the result of an in-flight AI request.
- AI-directed, bounded desktop task plans for allowlisted app/folder opening, explicit user-supplied HTTP(S) website navigation, exact user-supplied text entry, allowlisted user-named shortcuts, visible-window listing and exact-title window focus; NOVA previews every plan and requires approval before execution.
- Cooperative agent execution in a background worker, with a Stop task control/voice stop and a fail-closed 2-second Windows idle gate before each action. It pauses between steps while the user is active; an action already in progress may finish.
- Optional offline Vosk wake listening is exposed in the Voice tab. The user can install the small English model with a consent-gated, cancellable download into NOVA's app-data folder, or select an existing model folder. Downloading never enables the microphone; listening is a separate opt-in. The archive is size-bounded and its member paths are validated before extraction.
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

NOVA uses the bundled Piper en_US-joe-medium male voice for offline speech output. The
voice model is downloaded and SHA-256 verified during the Windows installer build, then
included with the application. The voice dataset is CC0 according to its upstream model
card. Piper TTS 1.9.0 runs locally through ONNX Runtime; it does not send speech text or
audio to a cloud TTS provider. A compatible installed male Windows SAPI voice is retained
as a fallback. Female voices are not selected by the default JARVIS profile.

At startup, NOVA preloads Piper on a background thread so the first spoken response does not
have to initialise the model. This uses additional memory while NOVA is running. The wake
listener remains a separate opt-in microphone feature. It uses Vosk locally, with a
restricted wake grammar for "Hey NOVA" and common speech-recognition variants; command
transcription remains local. Microphone audio is not uploaded. Once awake, only the recognised
command text is sent to the configured reasoning provider.

The Piper runtime is GPL-3.0; see the upstream license and the third-party notices. The
bundled Joe voice model card identifies its training dataset as CC0. These are separate
licenses: the runtime license does not replace the model's dataset license.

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

## Repository knowledge

NOVA can index selected public GitHub repositories as searchable technical
reference material. In Assistant chat, use `/repo add https://github.com/owner/repository`,
`/repo list`, or `/repo remove owner/repository`. Relevant excerpts are
retrieved into chat context; downloaded repository code is never executed.
See [repository knowledge setup](docs/REPOSITORY_KNOWLEDGE.md) for limits and
security details.

## File intelligence

Open File intelligence, choose a folder, and select Index folder. Indexing runs in the background and can be stopped between files. Search the local SQLite index by filename or extracted document text; type “show PDFs”, “show DOCX”, “show PPTX”, or “show XLSX” to list indexed files of that type. Select Find duplicates to compare same-size candidates by SHA-256. Double-click a result to open it.

The indexer and duplicate scanner do not move, rename, or delete source files. Large files above the extraction limit are still indexed by metadata but their contents are not extracted. A completed scan can take time depending on disk speed and folder size.

## Windows tools

The PC tools tab can open an explicit allowlist of common Windows apps and known folders. Diagnostics run only when requested and are read-only. NOVA does not execute arbitrary commands generated by an AI model. The task planner can run only the exact read-only diagnostic allowlist above, using fixed argument arrays rather than a shell. Destructive commands, command chaining, redirection, arbitrary PowerShell, file deletion/moving/overwriting, software installation and system-setting changes remain blocked or unimplemented. File deletion, moving, overwriting, software installation, browser form submission and system-setting changes are not implemented as automatic actions; future support must use clear confirmations and narrowly scoped permissions.


## Spreadsheets

NOVA can compare two rows of an Excel workbook and mark the differences, which is the job behind "here are two rows, find the differences and mark them yellow". Three tools do it:

- `read_sheet` opens a `.xlsx` or `.xlsm` workbook inside your home folder and shows its sheets, their size, and the first rows with their cell values, so the rows that get compared are the rows you meant.
- `diff_rows` compares two rows you paste into the chat. A row copied out of Excel is tab-separated; a comma-separated row or a list of cells also works. Nothing is written.
- `mark_sheet_diff` compares two rows in a workbook and fills every cell that differs yellow, in a copy saved beside the original as `name (differences).xlsx`. The original file is never written to, and a second run adds a time stamp instead of overwriting the first copy. The answer says which copy it made and how many yellow cells the saved file was checked for.

A blank cell and an empty string are the same thing, `10` and `10.0` are the same number, and a formula is compared by the value Excel last saved for it. If the two row numbers are missing, NOVA asks which rows it means rather than guessing.

## Long-term memory

NOVA stores user-approved memories in a local SQLite database under its per-user application data folder:
- Explicit commands such as `remember that I prefer concise answers` save a memory locally.
- With memory suggestions enabled, simple conversational patterns such as dreams, goals and preferences can trigger a confirmation prompt. Casual conversation is never silently saved.
- Say `show memories` or `what do you remember` to open the Memory tab. Select an entry and choose Forget selected, or use `forget all memories` after confirmation.
- Memory suggestions can be disabled in the Memory tab.
- Passwords, API keys, financial identifiers and several sensitive personal-data categories are rejected by the local memory filter.
- Relevant saved memories are included in a cloud AI request only after the normal per-request confirmation, which explicitly mentions them. Local files are not scanned into memory.
- Recall currently uses local keyword and topic-category matching, not embeddings. The candidate detector covers a limited set of phrasing patterns and will improve over time.

## Cloud task execution status

The private cloud prototype now supports this bounded flow:

1. Save a user-scoped task.
2. Attach a schema-validated plan and show its exact contents for review.
3. Approve the exact plan hash.
4. A separately authenticated worker claims a time-limited lease.
5. The worker can invoke the registered `create_code_project` handler through a lease-checked endpoint.
6. The handler stores a deterministic starter manifest in the user's private workspace. Repeated calls for the same task step return the original project using a persistent idempotency receipt.

Only one `create_code_project` step is currently admitted per worker task. This creates Python, JavaScript, or HTML starter files; it does not execute code, install packages, run tests, or change the local Windows computer. The repository now includes a persistent worker-process entrypoint and a worker Dockerfile, but neither is deployed. The worker can currently process only the deterministic starter-project capability; isolated execution sandboxes, a multi-hour coding loop, and cloud deployment are not yet present. The desktop now includes a Cloud Tasks panel for preparing a plan, reviewing its exact typed steps, and separately approving it into the queue. It also checks a user-scoped completed-delivery inbox on startup and every 60 seconds, asks before downloading a project, safely extracts it into the local NOVA Projects folder, opens that folder, and acknowledges the delivery. Enable **Start NOVA with Windows** in the tray menu to receive the prompt after a full restart; after sleep/wake, the timer checks again when Windows resumes. This notification path requires NOVA Cloud sign-in, a deployed API, and a separately hosted worker. It does not make a powered-off laptop run local work. To run the worker from the cloud directory in a configured private deployment, use `python -m nova_cloud.worker_service`; the API and worker must share the configured durable task and workspace databases. The current SQLite prototype is single-instance and is not suitable for horizontally scaled production. The endpoint is a runtime primitive for a future worker, not proof of a running autonomous agent.

## Cloud-first AI setup

NOVA's target experience is cloud-first: the Windows companion connects to a hosted NOVA service, and the service keeps model credentials on the server. The desktop must never contain a shared production token or model-provider master key.

**This connection is not ready for public use yet.** The repository contains a cloud API and an OIDC token-validation foundation, but it is not deployed and the desktop browser sign-in/PKCE and refresh-token lifecycle are not implemented. A development-only shared token can be used for private local testing; it is rejected when `NOVA_ENV=production`.

Live cloud inference requires an authorised host, a configured model gateway, and account-holder approval for any usage charges. Do not add secrets to Git, screenshots, chat, or the installer. Until the hosted service and individual sign-in are complete, the app cannot offer the final cloud-first experience.

## Optional legacy local voice

The current wake-word prototype uses an optional Vosk model and Windows microphone permission. It is not required for text chat. The planned cloud/OS speech experience should remove the need to download a speech model; microphone permission and a working input device will still be required. Hinglish recognition must be tested before claiming reliable support.

## Build executable (Windows)

    pip install -r requirements-build.txt
    pyinstaller NOVA.spec

Output: dist\NOVA\NOVA.exe.

GitHub Actions runs tests and builds the Windows app and installer. To create a downloadable private-repository preview, manually run **Actions → NOVA preview installer release → Run workflow**. That workflow reruns the full tests and build, then publishes the installer as a prerelease asset in the repository's Releases section (it avoids the exhausted Actions-artifact storage quota). The installer is unsigned. It must be installed and tested on the target Dynabook Portégé X30L-J before being treated as release-ready.

## Privacy and safety

- Voice listening is opt-in, visibly indicated in the Voice tab, and local-only; no microphone audio is sent to cloud providers by the wake listener.
- Local file parsing and indexing do not send document contents to AI.
- AI requests require a locally configured key, session opt-in and per-message confirmation; provider charges may apply.
- Credentials stay in a local .env file and must never be committed.
- File indexing and duplicate detection are read-only.
- PC actions are allowlisted. No arbitrary shell commands are executed from AI-generated text.
- Destructive or system-changing actions require explicit confirmation before any future implementation can perform them.

## Known limitations before release

- Cloud speech recognition and wake activation are not implemented yet; microphone permissions, device selection and Hinglish recognition still need testing.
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
