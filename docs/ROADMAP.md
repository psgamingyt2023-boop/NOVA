# NOVA development roadmap

This roadmap distinguishes implemented foundations from features that still require real-device validation.

## New product direction — Cloud-first autonomous NOVA

The target product is a cloud-powered autonomous agent with a lightweight Windows companion. This supersedes the local Ollama-first setup as the default experience. The architecture and release gates are documented in [CLOUD_AGENT_ARCHITECTURE.md](CLOUD_AGENT_ARCHITECTURE.md).

- [x] Define NOVA as the owner of task state, orchestration, permissions, verification and user-facing identity.
- [x] Define cloud-first architecture, isolated workspaces, artifact factory, teacher mode and safety model.
- [x] Add an authenticated FastAPI cloud service with server-side AI Gateway credentials and streamed chat.
- [x] Add a bounded task-planning endpoint with capability-specific argument schemas and server-owned approval policy.\n- [x] Add a text-only project-bundle validator with path traversal, secret-file, collision and size protections.
- [x] Add authenticated user-scoped SQLite project-manifest storage, list/detail APIs and per-account count/byte quotas; requires a persistent private volume and does not materialize or execute code.\n- [x] Add tested in-memory PPTX, DOCX, XLSX and text-first PDF builders; cloud workspace storage and API delivery remain pending.
- [x] Add separate GitHub Actions tests for the cloud API and planner.
- [ ] Deploy the cloud API with private access; store provider keys only server-side.
- [ ] Add desktop sign-in, secure streaming connection, task progress and cancellation.
- [x] Remove local model/Ollama installation as a prerequisite for the default text-chat experience; cloud deployment/sign-in still pending.
- [ ] Add cost quotas, transparent usage and explicit consent for billable actions.
- [ ] Persist and validate PPTX, DOCX, XLSX and PDF deliverables inside cloud task workspaces.
- [ ] Add isolated autonomous coding workspaces with dependency installation, iterative tests, builds, checkpoints and project export. Current project storage is manifest-only; no code execution exists.
- [ ] Add managed browser automation and safe local desktop action bridge.
- [x] Add a separate, OIDC-protected Vercel realtime voice token broker foundation with a fixed model, 10-minute client tokens, no-store responses and no client exposure of the Gateway key; not deployed or connected to desktop yet.
- [ ] Complete desktop sign-in/PKCE and connect the tray microphone/wake-word bridge to the realtime session; add visible mic status, privacy controls, Hinglish tests and cost limits.
- [ ] Add voice without a separately downloaded local model where supported, plus microphone test and text fallback.
- [ ] Add teacher/classroom workflow templates, source verification and inspectable deliverables.

## Phase 1 — Desktop foundation and local file intelligence

- [x] Native PySide6 desktop shell, tray-first launch and floating orb.
- [x] Orb entrance animation and click-to-open behaviour.
- [x] Global shortcut Ctrl+Alt+Space using Windows RegisterHotKey.
- [x] Optional per-user Windows sign-in startup.
- [x] Incremental read-only file scanner and SQLite full-text index.
- [x] Local TXT/Markdown/CSV/LOG/PDF/DOCX/PPTX/XLSX extraction.
- [x] File-type listing for indexed documents.
- [x] Read-only duplicate scan with disk-backed inventory and streaming SHA-256.
- [x] Cancellation controls for long-running scans.

## Phase 2 — AI intelligence

- [x] Claude and Gemini provider adapters with timeouts and clear errors.
- [x] Prompt router and configured-provider fallback.
- [x] Recent conversation context and local settings persistence.
- [x] Local SQLite long-term memory with explicit save commands, user-approved suggestions, topic-aware recall and delete controls.
- [x] Local .env credentials excluded from Git.
- [x] Paid network requests disabled by default; session opt-in and per-message confirmation.
- [x] Provider attribution and cost warning.

## Phase 3 — Voice

- [x] Optional local Vosk wake phrase foundation for “Hey NOVA”.
- [x] Microphone listening disabled by default and controlled by a visible setting.
- [x] No cloud audio streaming in the wake listener.
- [x] Optional local Windows SAPI speech output.
- [x] Persisted preference for an installed female Windows voice; no silent fallback to a different voice when female is selected.
- [x] Spoken-reply preference persists and defaults on.
- [x] Recognise “NOVA stop” / “stop NOVA” independently of the wake window.
- [x] Best-effort preference for an installed female voice.
- [ ] Ship a small, licensed, tested speech model or provide a verified model download/setup flow.
- [ ] Validate wake phrase detection, false positives, microphone selection and cancellation on Dynabook.
- [ ] Improve Hinglish speech-to-text and pronunciation; current English model support is limited.
- [ ] Complete hands-free conversational loop with explicit confirmation before network AI requests.
- [ ] Orb states for idle, listening, thinking, speaking and errors.

## Phase 4 — Windows assistance

- [x] Allowlisted launch of selected apps and known folders.
- [x] On-demand read-only system and battery diagnostics.
- [x] Explicit no-arbitrary-shell boundary.
- [x] Confirmed desktop input primitives: typed text, approved keyboard shortcuts, screen-coordinate clicks with bounds checks and PyAutoGUI fail-safe.
- [x] HTTP(S)-only browser launch and visible-window listing/focus through Windows UI Automation.
- [x] Explicit local screen capture preview; no automatic upload.
- [ ] Configurable keyboard shortcut.
- [x] AI-directed bounded action plans with strict JSON validation, a fixed action registry, exact plan preview and user approval before execution (currently app/folder opening, visible-window listing and exact-title focus only).
- [ ] AI-directed screenshot interpretation and broader multi-step computer use across arbitrary app interfaces.
- [ ] Expand memory extraction, richer semantic recall, memory conflict resolution and import/export controls; current recall is local keyword/topic matching only.
- [x] Stop planned desktop tasks between actions; suppress cancelled planning results and expose a Stop task control plus voice stop command. In-flight provider HTTP requests and an action already running are not forcibly interrupted.
- [ ] Reliable global emergency stop for every active agent, browser, coding, install and file task.
- [x] Add cooperative stop and fail-closed Windows user-idle detection; the agent waits for at least 2 seconds of inactivity before each action (must be hardware-tested).
- [ ] Add configurable user-activity pause/resume policy and verify that active user input reliably pauses automation on the Dynabook.
- [ ] Long-running coding agent with workspace confinement, iterative code generation, tests, builds, progress checkpoints and recovery after interruption.
- [ ] Package installation and app deployment with package/source review, explicit per-install confirmation and rollback guidance.
- [ ] Shopping/order preparation only; require explicit adult/user approval for every purchase and final checkout.
- [ ] Browser DOM automation with confirmation before form submission, downloads or purchases.
- [ ] AI screen understanding only when explicitly requested, with clear capture indicator.
- [ ] Natural-language file search and preview across indexed content.
- [ ] Copy/move workflows with preview and confirmation.
- [ ] Duplicate cleanup with candidate review and confirmation; never auto-delete.
- [ ] Settings and system actions with narrow allowlists and confirmation.

## Phase 5 — Reliability and release

- [ ] CI test suite passes on latest commit.
- [ ] PyInstaller portable build and Inno Setup installer complete successfully.
- [ ] Install, launch, tray, startup, update and uninstall tested on target Dynabook.
- [ ] Measure idle CPU/RAM, startup time, battery impact and scan responsiveness on hardware.
- [ ] Test indexing recovery, cancellation, inaccessible files, long paths and large folders.
- [ ] Test voice microphone availability, model load time, CPU/RAM and wake false-positive rate.
- [ ] Add crash logging with user-controlled local log access.
- [ ] Versioned release notes and signed installer (signing optional).

## Acceptance checks

- App can start quietly in tray and be reached from Start Menu/tray.
- Orb appears only on activation and clicking it opens the full app.
- Hotkey and voice activation work without a persistent full-window UI.
- Voice is visibly opt-in and audio is not silently streamed to cloud services.
- File indexing/search and duplicate detection never modify source files.
- Long scans can be cancelled and do not load all file contents into RAM.
- AI requests are never made without local credentials, session opt-in and per-request confirmation.
- Arbitrary AI-generated shell commands are never executed.
- Destructive/system-changing actions require clear, specific confirmation.
- Installer is tested on the actual target laptop before calling the release complete.
