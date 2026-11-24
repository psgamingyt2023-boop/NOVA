# NOVA Cloud Agent Architecture

## Product direction

NOVA is a cloud-powered autonomous desktop agent with one identity, one task state, and a local Windows companion. It is not a chat window that forwards every prompt to a provider. The cloud service owns task orchestration; specialist models are replaceable reasoning engines.

The target experience is that a user gives NOVA an outcome ("build an attendance app", "prepare a PowerPoint", "research and write a report") and NOVA plans, executes, checks its work, recovers from ordinary errors, and returns a finished artifact. The user should not need to install a local LLM, Ollama, or a speech model.

## Hard constraints and honest product promises

- Cloud inference requires a hosted service and authorised model access. It is not automatically free. Either the operator supplies funded provider credentials, or users connect their own account. Never hide costs or send paid requests without consent.
- A cloud backend must be deployed and secured before a desktop client can use it. A desktop installer alone cannot provide a cloud brain.
- Microphone access still requires Windows permission and a working input device. Browser speech recognition is a progressive enhancement, not a guarantee; always provide keyboard/text fallback.
- Local computer control requires a Windows companion, Windows permissions, and the applications/tools that are actually available on that machine. School-managed PCs may block installs, automation, downloads, or network access.
- No assistant can promise zero risk. NOVA must fail closed, preview sensitive changes, and verify outcomes.
- Proprietary model weights and private system prompts cannot be copied or merged. NOVA can combine accessible models through shared orchestration, tool interfaces, memory, evaluation and verification.

## System architecture

### 1. NOVA Cloud Orchestrator

A hosted API (initially FastAPI) authenticates each desktop client and owns:
- conversation and task state;
- intent classification and task decomposition;
- policy and permission checks;
- specialist model selection and structured-output validation;
- tool routing and execution state;
- progress events, retries, checkpoints and cancellation;
- artifact storage, retention and download permissions;
- final verification and a single NOVA response.

The desktop client never receives provider master keys. Keys live in a server-side secret manager. Use per-user authentication, rate limits, quotas, audit records, encrypted transport, and short-lived artifact URLs. Do not deploy a public unauthenticated agent endpoint.

### 2. Specialist intelligence

Provider adapters may call one or more authorised model APIs for planning, coding, visual understanding, research or review. NOVA remains the orchestrator and user-facing identity. A small local deterministic layer handles trivial actions without a model call. Do not imply that proprietary model internals have been merged.

### 3. Isolated task workspaces

Long-running coding and document tasks run in disposable, isolated workspaces rather than directly on the user's Windows system:
- create a task-scoped workspace;
- generate and edit files;
- install dependencies only inside that workspace;
- run tests, linters and builds;
- inspect errors and iterate within bounded budgets;
- checkpoint files and logs;
- scan outputs and package the deliverable;
- return artifacts for user review/download.

Network access and package installation should be constrained by policy. A first text-only project-manifest validator rejects traversal paths, Windows drive paths, secret/key files, dependency directories, duplicate/case-colliding paths, binary null bytes and oversized bundles. Authenticated APIs now store and retrieve those manifests in a user-scoped SQLite prototype with per-account count and byte quotas. This is not yet a code workspace: it does not materialize files, install dependencies, or run code. The prototype requires a private persistent volume and must be replaced by managed durable storage for multi-instance/production deployment. A real isolated worker, dependency policy, artifact storage and execution budgets are still required. Never execute model-generated shell text on the host desktop. Use typed tool calls and fixed executables/argument arrays. Require approval before installing software on the user's actual PC, changing Windows, accessing protected folders, or running a project locally.

### 4. Artifact factory

Provide dedicated, tested generators for:
- PowerPoint (.pptx): layouts, speaker notes, charts, diagrams and citations;
- Word (.docx): styles, headings, tables and references;
- Excel (.xlsx): formulas, charts, validation and formatting;
- PDF: generated from reviewed source documents;
- images/diagrams and code project archives.

The cloud workspace should verify that each file opens and has expected content before marking it complete. Tested in-memory DOCX, PPTX, XLSX and text-first PDF builders now exist with bounded input schemas and authenticated download endpoints. The API streams generated bytes directly to the client; persistent task-workspace storage, background generation jobs and durable artifact history are still pending. Never claim that a deck contains animations, charts, references or other features unless they were actually generated and checked.

### 5. NOVA Windows companion

Keep the native PySide6 app lightweight. It is responsible for:
- sign-in and secure cloud connection;
- tray/orb and keyboard activation;
- text chat and voice capture when explicitly enabled;
- displaying task plans, progress, approvals, logs and results;
- local registered actions such as opening an approved app or browser page;
- safe transfer of requested artifacts to a user-selected folder;
- global stop/pause controls.

The desktop should not need a local LLM or large speech model. Prefer browser/OS speech services when available, with clear disclosure and text fallback. Do not silently stream microphone audio or screen contents.

## Task lifecycle

1. Receive the user's desired outcome.
2. Classify the task: answer-only, cloud artifact, research, browser workflow, or local desktop action.
3. Draft a structured plan with tools, expected outputs, dependencies, data access and risk level.
4. Show a concise preview for actions that affect the user's PC, accounts, files, purchases, or privacy. Ask for approval before those actions.
5. Execute in the least-privileged environment: cloud sandbox for coding/documents; local registered actions only when required.
6. Stream visible progress and allow pause/stop.
7. Verify outputs with tests, file-open checks, citations or action-result checks.
8. If verification fails, diagnose and retry within explicit time/cost/resource limits.
9. Present deliverables, limitations, and any remaining manual steps.

## Permission model

### No extra confirmation for
- ordinary questions and explanations;
- drafting content in an isolated cloud workspace;
- creating a new task-scoped file in the cloud workspace;
- read-only research within configured sources.

### Approval required
- installing software on the user's computer;
- changing Windows settings, drivers, firmware or security settings;
- deleting, moving or overwriting local files;
- accessing private folders, camera, microphone or screen capture;
- submitting forms, sending messages, publishing content or sharing files;
- purchases, subscriptions or actions that incur charges;
- running downloaded code or opening untrusted attachments.

Approvals must describe the exact action, target, expected effect and reversibility. A broad "yes" must not authorise unrelated future actions. Stop must cancel queued steps and prevent new steps from starting.

## Teacher / classroom mode

A teacher-facing profile should make tasks simple to start and outputs easy to inspect:
- clear task templates for lessons, presentations, worksheets, quizzes, reports and coding projects;
- progress view with current step and blockers;
- editable source files plus final export;
- citations and source list for research;
- no fabricated references or claims;
- teacher-controlled retention and sharing;
- no hidden access to student accounts, school systems or private data.

Do not market NOVA as able to bypass school device restrictions. It should explain when a school policy or missing application prevents an action.

## Delivery phases

### Phase A — Cloud foundation
- Deploy authenticated API and secure secret management.
- Add desktop sign-in, cloud health checks and streaming task events.
- Remove local Ollama/model download as a prerequisite.
- Add explicit cost/quota controls and provider configuration.
- Keep current local-only mode as an optional fallback, not the default setup path.

### Phase B — Cloud artifact workspace
- Isolated task workspace, artifact storage and downloads.
- PPTX/DOCX/XLSX/PDF generation and validation.
- Research with source tracking and citation checks.

### Phase C — Autonomous coding
- Project scaffolding for common stacks.
- Workspace-only dependency installation.
- Iterative edit/test/fix/build loop with checkpoints.
- Export runnable project and setup notes.
- Local installation/deployment only after specific approval.

### Phase D — Browser and desktop agent
- Browser automation in a managed browser session.
- Desktop screen understanding only with an explicit capture indicator.
- Typed, registered local actions; no unrestricted shell.
- Approval gates for forms, downloads, publishing and purchases.
- Reliable global stop and recovery.

### Phase E — Voice and classroom release
- Voice activation without requiring a separately downloaded local model where OS/browser support exists.
- Microphone device test, permission diagnostics, language selection and visible listening state.
- Hinglish/English recognition evaluation on real microphones.
- Teacher mode, auditability, accessibility and school-device compatibility testing.

## Release acceptance criteria

- Fresh Windows install does not require Ollama or a multi-GB local model.
- User can sign in and issue a text command; cloud service returns streamed progress.
- A sample presentation, spreadsheet, document and coding project are generated and independently validated.
- Coding tasks install packages only in an isolated workspace and report test results.
- No provider key is embedded in the desktop app or repository.
- No local destructive/system-changing action occurs without a specific approval.
- Stop prevents new actions and cancels queued work.
- Microphone denial or unsupported browser speech never blocks text use.
- Privacy, retention, cost and school-device limitations are clearly explained.
- End-to-end tests and a real Windows hardware test pass before release.
