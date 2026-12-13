# NOVA multi-model intelligence and coding architecture

## Product target

NOVA is one assistant with one identity, one conversation history, one permission system and a replaceable set of specialist inference engines. It should not present a pile of separate chatbots to the user.

## Research notes

- Instagram creator workflows increasingly combine task-specific tools rather than expecting one model to do every job. A 2026 creator workflow walkthrough describes using Manus for video analysis and planning, image/video generation tools for media, and Claude Code/Cursor with Obsidian for code and file automation. These are coordinated tools, not merged model weights.
- Meta's Edits assistant is an example of a task-specific creator assistant: it combines account metrics, comments, trends and audience context to help creators make decisions.
- The 2026 IEEE AIMA paper describes a multi-agent Instagram workflow with deep search, content strategy, multi-LLM voting/LLM-as-judge, and performance observation with historical retrieval.
- A 2026 peer-reviewed survey describes a common agent architecture: a core model, tool layer, external memory and planning component. It also identifies coordination failures, duplicated work and inconsistent state as key risks.
- OpenHands Agent Server/SDK is a relevant open-source coding-agent backend: it supports repository work, tool execution and isolated workspaces, and can connect to multiple coding agents/backends. It is a candidate integration, not yet bundled into NOVA.

## NOVA's current implementation

1. **Single orchestration front door:** `NOVAEngine` owns user-facing identity, local handling, task classification and final response validation.
2. **Task specialists:** coding, research, planning, analysis and general profiles are selected from the request and injected into the same model route.
3. **Free-first model chain:** the default primary model is `openai/gpt-oss-120b` on Groq's free plan; `openai/gpt-oss-20b` and `qwen/qwen3.8-27b` are the configured fallbacks. Gemini 3.8 Flash and its Flash fallbacks remain a supported alternate route when `GEMINI_API_KEY` is set. Model availability and free-tier quotas are controlled by the providers and can change.
4. **Coding review loop:** coding requests can receive a first draft from the primary route, an independent critique from a second Gemini model (default Gemini 3.7 Flash), then a final synthesis from the primary route. This is a multi-model review pipeline, not a merger of model weights. It can be disabled with `NOVA_CODE_REVIEW_ENABLED=false`.
5. **Optional paid model families:** OpenAI Responses API and Claude are available as optional adapters. Deep coding tasks route to OpenAI first when its credential is present and `NOVA_ALLOW_PAID_PROVIDERS=true`, otherwise Claude if configured. Paid providers are never selected by default; account-owner approval is required before enabling them. OpenAI's current API uses the Responses API, not the retired Assistants API.
6. **Fast wake acknowledgement:** "Hey NOVA" triggers a local deterministic "Yes, Sir?" response without waiting for a cloud inference request.
7. **Voice choices:** Windows voice selection includes masculine, feminine and system-default options. The custom user-selected voice provider is a separate integration still to be connected.
8. **Firebase identity:** Firebase authentication is for sign-in/session identity only. It does not provide model inference or compute.

## Coding-agent target architecture

A strong repository coding workflow should use a manager/worker pattern with bounded stages:

- **Repository analyst:** map files, framework, dependencies, tests and project conventions before editing.
- **Architect/planner:** break the request into small, verifiable implementation tasks.
- **Implementer:** edit only the selected workspace, keep diffs small, and record every file changed.
- **Test engineer:** run the project's existing test/build/lint commands in an isolated workspace and capture exact output.
- **Independent reviewer:** inspect the diff for correctness, security, performance, compatibility and missing tests.
- **Repair loop:** feed concrete test/review failures back to the implementer for a bounded number of retries.
- **Final verifier:** compare the original acceptance criteria with actual test results and report what did and did not pass.

Use shared structured task state, not long free-form agent-to-agent chat. Cap retries and model calls, cache repository context, and route simple subtasks to cheaper models. The user sees one progress stream and one final report.

## Voice interaction target

- Wake-word detection and acknowledgement remain local for low latency.
- The assistant should acknowledge first, then process the user's command.
- Speech recognition should support English and Hinglish, with confidence handling and a text fallback.
- Speech output should be interruptible; "NOVA stop" remains a local command.
- Do not upload continuous microphone audio. Any remote speech service must be explicitly enabled.

## Not yet complete

- Actual repository-aware code editing and test execution loop.
- OpenHands/ACP backend integration and isolated workspaces.
- Additional live routing to other model families and specialist coding-agent backends.
- A full streaming speech pipeline and custom voice provider.
- Hinglish speech recognition validation.
- Production cloud deployment and Firebase token verification on the server.

## Engineering rules

- Never call an unavailable provider and pretend it succeeded.
- Do not assume that adding agents improves quality; measure it on real tasks.
- Every code change must have a diff, tests and a final verification report.
- No unrestricted shell execution. Code tasks run in a clearly selected workspace and use explicit user approval for writes/builds.
- Keep provider credentials in OS credential storage or server-side secret storage; never commit keys.
- Do not deploy cloud resources or enable billing without the account owner's explicit approval.


## Optional OpenAI model family

The OpenAI adapter uses the Responses API with application-owned instructions and
conversation history. Its default model is `gpt-6.2-sol`; an account owner can
choose another model through `NOVA_OPENAI_MODEL`. OpenAI API access is a paid
service, is not part of Firebase sign-in, and is not assumed to be free. NOVA
will not select it unless `NOVA_ALLOW_PAID_PROVIDERS=true` is explicitly set
and an OpenAI key is already present in secure credential storage.
