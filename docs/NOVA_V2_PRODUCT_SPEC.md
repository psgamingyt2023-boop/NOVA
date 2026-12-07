# NOVA V2 — Voice-first desktop companion

Status: product specification and implementation contract. This document does not claim that the listed target features are implemented.

## Product promise

NOVA is one assistant with one identity. Local orchestration owns conversation state, memory, permissions, tool execution, cancellation and verification. Model providers are replaceable reasoning engines behind that boundary. A provider must never be able to grant itself desktop permissions or claim an action succeeded.

The Windows app should feel like a polished, voice-first JARVIS-inspired prototype: minimal, responsive, calm, and useful during a live demonstration. It must remain honest about connectivity, model availability and actions actually completed.

## First-run experience

1. Installer completes and launches NOVA.
2. A focused welcome popup explains microphone, cloud AI and local PC permissions in plain language, with **Continue with Google** and **Use local mode** choices.
3. Continue with Google starts the system-browser OAuth 2.0 Authorization Code flow with PKCE using a Google OAuth Desktop client, then exchanges the Google ID token through Firebase Authentication.
4. NOVA validates callback state, exchanges the code, and sends the Google OIDC ID token to Firebase Authentication. The Firebase refresh token is stored in Windows Credential Manager, never in source code or plain settings, and restored on later launches.
5. After successful sign-in, NOVA opens the main assistant screen and offers microphone permission. Microphone access is explicit and visible.
6. If Firebase Web API key or Google OAuth Desktop client ID is not configured, NOVA must guide the user to configure them and preserve a working local/demo mode. It must never display a dead-end login prompt or pretend sign-in succeeded.

Google sign-in identifies the user; it does not itself provide an AI model, hosting, or free inference. Gemini inference is configured separately and its key is stored in Windows Credential Manager. Firebase Firestore sync remains optional and is not yet implemented. Provider free-tier limits must be disclosed. Any billable inference needs a disclosed limit and account-owner approval.

## Main interface

- One compact home screen: animated central orb, live transcript/conversation, one command composer, microphone state and a clear stop control.
- A three-line menu holds Settings, Memory, File Search, PC Tools, Task History, Diagnostics and About.
- Remove the current multi-tab dashboard from the primary path. Specialist tools remain accessible from the menu, not deleted.
- Orb states: idle, listening, thinking, speaking, working, paused, error and offline. Motion must be subtle, GPU-light and respect reduced-motion preferences.
- Show when the microphone is active and whether audio is local-only or being sent to a cloud voice service.
- Never use decorative status to imply a task is running when it is not.

## Conversation and language

- Default response and speech language: natural Hinglish (Roman Hindi mixed with English), not forced literal translation.
- Voice/text commands 'speak in English' and 'English mein baat karo' switch the persistent language preference to English.
- 'default language' / 'Hinglish mein wapas aao' restores Hinglish.
- Persist the preference locally and expose it in Settings.
- Keep recent conversation context and user-approved memory; support explicit forget controls.
- Personality: warm, witty when appropriate, attentive, emotionally aware in tone, honest, and professional during tasks. NOVA is an AI assistant, not a human or a substitute for real relationships. It addresses the user as **Sir**.
- Do not fake emotions, claim human feelings, or use manipulative attachment language.

## Voice architecture

- Wake-word engine is a low-resource local component and listens only after clear microphone opt-in.
- After wake, capture a bounded utterance and route it to speech recognition; provide a push-to-talk fallback.
- Use a pluggable speech-to-text adapter with Hinglish/English support. Test real mixed-language phrases.
- Use a pluggable TTS adapter. ElevenLabs is an optional voice provider; its API key remains server-side or in secure OS storage, never in Git. A user-provided voice ID/link is configuration, not authorization to copy or impersonate another person's voice. Voice cloning requires rights/consent.
- Avoid always-on cloud audio. Wake detection stays local; only the utterance is sent to a cloud voice service when the user has enabled it and the UI indicates streaming.
- 'NOVA stop' must stop speech and cancel or safely pause active work. Show the current task state.

## Intelligence and PC control

- One orchestration layer: intent routing, conversation, memory retrieval, specialist calls, task plans, action registry, permission checks, execution, verification and progress reporting.
- Local deterministic capabilities work without sign-in: greetings, help, app launch allowlist, read-only diagnostics and local file search.
- Cloud reasoning is optional and only active after user consent plus a configured Gemini/provider credential. Firebase sign-in is identity, not inference. Provide a clear offline/local status rather than a login loop.
- PC actions are typed, schema-validated and allowlisted. Never execute arbitrary model-generated shell or PowerShell.
- Each multi-step plan is previewed. Sensitive actions (installing software, changing settings, moving/deleting files, sending messages, purchases, account changes) require specific confirmation immediately before execution.
- Use visible foreground automation; never secretly take over the cursor. Pause on user activity and provide an emergency stop.
- Verify every action from observable results before saying it is complete. Log progress and failures in plain language.
- Long-running coding/build tasks need isolated workspaces, checkpoints, bounded resource usage, test/build feedback and explicit export/install approvals. They are not represented as complete until implemented.

## Performance and reliability

- Target low idle CPU/RAM and battery impact on the Dynabook (11th-gen i7, Iris Xe, 16 GB RAM); measure on hardware before making performance claims.
- Avoid requiring a large local LLM on the laptop. Local models are optional and must be selected only after measuring memory and latency.
- Startup, wake listening, TTS and UI animation must be independently controllable.
- No silent background downloads, microphone use, cloud audio, paid API calls, installs or destructive actions.
- The installer is not a release candidate until installation, first-run sign-in, voice, stop, restart, uninstall and resource use are tested on the target laptop.

## Workshop demo acceptance

A reliable short demo is more valuable than a long feature list:
1. Launch NOVA and complete first-run setup without a dead end.
2. Say 'Hey NOVA' and ask a Hinglish question.
3. Switch to English and demonstrate that the preference persists.
4. Ask NOVA to open a safe, allowlisted desktop app or locate a local file.
5. Show visible task progress and verified completion.
6. Say 'NOVA stop' during a response/task and show cancellation.
7. Open the three-line menu and show advanced tools are neatly tucked away.

No network service, Google OAuth client, ElevenLabs credential, or paid provider is assumed to exist until configured and tested.