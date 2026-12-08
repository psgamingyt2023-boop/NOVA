# NOVA Unified Brain — Architecture and Integration Plan

## Product rule

NOVA is one assistant, one identity, one conversation/task state and one permission authority. Model providers, specialist agents and tools are replaceable internal capabilities. They do not speak as separate assistants or grant themselves permissions.

The existing PySide6 desktop, floating orb, tray, shortcut, language preferences, local file index, memory foundation and bounded desktop executor are preserved. The new brain is introduced behind stable contracts, then integrated incrementally.

## Research synthesis

| Reference | Pattern | NOVA adaptation |
|---|---|---|
| PersonalJarvis | Multi-provider model roles, coding CLIs, voice and agent teams | Provider-neutral roles and one task coordinator |
| Sentient | Reusable agent loop, task lifecycle, durable memory and scheduled work | One loop shared by chat, voice and background tasks; implementation not copied due AGPL |
| OpenDex | Voice-first loop, typed IPC, theme registry, interruptible tools | Orb as a state-driven view over brain events |
| Greninja | Windows accessibility and local speech pipeline | Optional local Windows adapters; no source reuse without licence |
| Jarvis Desktop Assistant | Small local voice path, state machine, research and HUD | Lightweight speech and deterministic fast paths; no source reuse without licence |
| Windows Jarvis | Tool-calling local model and fixed Windows capability registry | Optional local model adapter, never arbitrary host commands |

## Licensing and provenance

- PersonalJarvis is Apache-2.0 in its current main branch. Preserve upstream LICENSE and NOTICE material for any copied/adapted code.
- OpenDex and itvikash/jarvis are MIT. Preserve copyright and licence notices for any copied/adapted code.
- Sentient is AGPL-3.0. Do not transplant its implementation into NOVA without an explicit licensing decision and compliance plan.
- No root LICENSE file was found for Greninja-Personal_Assistant or cowebsLB/jarvis-desktop-assistant during this review. Treat their source as unavailable for reuse unless the authors provide a licence.
- Default strategy: clean-room NOVA implementation plus clearly attributed compatible components. No bulk repository copying, no renamed code dumps, and no removal of upstream notices.

## Target architecture

```
PySide6 desktop + orb
  ├── Voice I/O (opt-in mic, wake phrase, STT/TTS)
  ├── Chat / task timeline / approvals / Stop
  └── typed local interface
          |
          v
NOVA Brain (single orchestration authority)
  ├── Intent + fast deterministic path
  ├── Conversation and task state
  ├── Model-role router: fast / primary / planner / coder / reviewer / vision / voice
  ├── Tool registry + deterministic risk policy
  ├── Memory retrieval / user-approved memory writes
  ├── Long-running task manager: checkpoints, retries, cancellation
  ├── Verification and result synthesis
  └── Event stream: thinking / tool / approval / progress / completed / failed
          |
          +--> local model adapters (optional)
          +--> authorised cloud model adapters
          +--> registered Windows capabilities
          +--> isolated coding workspace (future; never host shell)
          +--> research/browser and artifact workers (future)
```

## Implementation status

### Added on feature branch

- Typed provider-neutral brain contracts and a bounded tool orchestrator in `app/brain/`.
- Exact tool-call approval IDs and locally-owned risk levels.
- A queued offline pyttsx3/SAPI speech adapter in `app/brain/speech.py`, adapted from itvikash/jarvis under MIT and recorded in `third_party/THIRD_PARTY_NOTICES.md`.
- Unit tests for the orchestration and speech adapter.

These modules are foundations and are not yet connected to the production chat/voice UI. Existing production planner, executor, Vosk wake listener, voice settings and orb remain the active runtime until integration is complete and tested.

## Integration sequence

1. Adapt the existing provider router to `ModelRouter`; do not introduce duplicate API-key storage.
2. Adapt the existing planner/action registry to `ToolSpec`; all host actions stay allowlisted.
3. Route both typed chat and voice turns through the same `NOVABrain`.
4. Feed brain events into the existing orb states: idle, listening, thinking, speaking, approval, stopped and error.
5. Add SQLite task events/checkpoints and user-approved memory writes.
6. Add specialist coder/reviewer roles. Generated code stays in a disposable workspace; preview, test and review before export. Never run arbitrary generated code on the host.
7. Add local/cloud STT/TTS provider selection with clear indicators, offline fallback and explicit consent for network or billable requests.

## Voice experience

- Wake phrase: “Hey NOVA”; spoken acknowledgement: “Yes, Sir?”
- NOVA addresses the user as “Sir”; English/Hinglish follows the saved language setting.
- One speech session at a time; visible microphone state; opt-in listening.
- Stop must cancel queued speech and prevent subsequent task steps.
- The new speech adapter is optional and must be wired to the existing voice settings before it becomes active.

## Coding experience

- One task manager owns progress, cancellation, checkpoints and final verification.
- Planner, coder and reviewer are internal model roles, not separate user-facing assistants.
- Coding agents edit only a task-scoped workspace.
- Dependency installation, code execution and host changes remain disabled until a disposable sandbox and explicit user approval are implemented.
- Never commit API secrets or expose provider keys to the UI.

## Device budget

Target hardware is the Dynabook Portégé X30L-J with an 11th-gen i7, Iris Xe and roughly 16 GB RAM. Keep the desktop lightweight. Heavy reasoning uses authorised cloud models only when enabled; optional local models must be small and benchmarked. No always-on large local LLM or multiple simultaneous speech engines.

## Not complete yet

This branch is not a finished replacement installer. The brain modules are not wired into the production UI, no full autonomous coding loop is active, no new voice provider has been activated, and no installer has been built from this branch.
