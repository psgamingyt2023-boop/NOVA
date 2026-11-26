# NOVA Cloud v1

This folder contains the first independently deployable cloud-service component. It is deliberately separate from the Windows desktop runtime.

## What is implemented

- FastAPI service with a public liveness endpoint.
- Bearer-token protected status, streamed chat, task-planning and artifact endpoints.
- Production OIDC/JWKS validation with issuer, audience, expiry, issued-at and subject checks.
- Static development bearer token is rejected when `NOVA_ENV=production`.
- Server-side Vercel AI Gateway adapter using the OpenAI-compatible Chat Completions API.
- Server-side-only model credentials; no provider key is sent to the desktop.
- Server-sent events (SSE) for streamed assistant text.
- Authenticated `/v1/research` endpoint for source-aware public web search through a NOVA-operated or configured SearXNG metasearch instance. This avoids requiring a Google Search API key for public web queries when the search instance is configured with supported engines; it does not access private Google accounts.
- An authenticated `/v1/plan` endpoint that turns a task into a bounded, typed proposal.
- An approval-gated worker queue: plans must match the saved task, contain only cloud-workspace capabilities, and be explicitly approved by hash before a worker can claim them.
- Internal worker endpoints with a separate high-entropy secret, atomic SQLite leases, bounded retries, heartbeat/progress reporting, bounded 250-event task histories, completion events, and cooperative cancellation checkpoints. The persistent worker process renews active leases during longer typed steps, observes cancellation, and refuses to mark work complete after lease-renewal failure.
- Server-owned execution-zone and approval policy; the model cannot downgrade an approval requirement.
- Closed, capability-specific argument schemas; unsupported keys (including shell/script fields), missing required values, wrong types, control characters and credential-bearing form URLs are rejected.
- Bounded conversation history and request validation.
- Text-only project bundle validator with strict relative paths, secret-file and private-key exclusions, case-collision checks, and per-file/total size limits. Before storage, the worker statically parses generated Python, JSON, TOML and HTML files and performs a basic CSS brace-balance check; unsupported file types are reported as skipped. This is not a runtime test and does not execute generated code.
- Authenticated user-scoped project manifest storage and list/detail APIs, with SQLite persistence, private file permissions, per-account project-count and storage quotas. `POST /v1/projects/scaffold` creates deterministic Python, JavaScript or HTML starter files from a strict specification; user descriptions/features are README text only. A typed workspace capability registry currently implements only `create_code_project`; the worker can execute this one registered capability after exact-plan approval and a valid lease. `GET /v1/projects/{id}/download` returns a ZIP archive in memory to the owning user only; archive paths are revalidated and files are not written to the cloud host. This stores text manifests only; it does not execute code.
- Authenticated `POST /v1/artifacts/{kind}` downloads for `presentation`, `document`, `spreadsheet` and `pdf`.
- In-memory editable PPTX, DOCX, XLSX and text-first PDF generators with bounded schemas; spreadsheet strings are forced to literal text to prevent formula injection.
- Streaming 1 MB request-body limit for artifact specifications, safe attachment headers, private/no-store caching and content-type sniffing protection.
- Tests for authentication, validation, artifact formats/download headers, request limits, configuration and health checks.

## What is not implemented yet

This is **not** the autonomous agent release. A persistent worker process exists and can poll the queue, but its only executable capability is a deterministic project-starter scaffold. It does not run generated code, install dependencies, invoke arbitrary shell commands, or provide an isolated coding sandbox. The current desktop Cloud Tasks panel also admits only one project-generation step per task. Static validation does not prove runtime correctness, and JavaScript source is currently reported as skipped rather than executed. There is no isolated runtime sandbox yet. It also does not yet have browser automation, desktop tools, persistent artifact storage, desktop sign-in/PKCE screens, usage quotas, or billing controls. Generated artifacts are returned directly from memory and are not saved in cloud workspaces. The chat endpoint cannot execute computer actions. The planner can propose typed steps, but only the registered worker capability is executable. Do not present this service as a completed autonomous assistant.

### Isolated execution boundary (not enabled)

`nova_cloud.sandbox_contract` now defines a fail-closed contract for a future
project runner. It accepts only named execution profiles (never arbitrary
commands), validates strict wall-clock, memory, CPU, process and workspace
limits, and requires network access to be disabled. The capability report
explicitly lists the isolation controls required before implementation.

**This is a policy boundary, not a sandbox.** There is no container or microVM
launcher, no generated-code execution, and no dependency installation. The
module always reports execution as unavailable; setting an environment
variable cannot turn it on. A future backend must provide a separately reviewed
isolation boundary, ephemeral per-task storage, no host mounts or credentials,
resource enforcement, bounded logs and verified teardown before any execution
capability is registered.

## Configuration

Set these variables in the cloud host's encrypted environment settings:

- `NOVA_ENV=production`: enables production authentication requirements.
- `NOVA_OIDC_ISSUER`: exact issuer URL configured by the chosen identity provider.
- `NOVA_OIDC_AUDIENCE`: API audience/client resource identifier expected in access tokens.
- `NOVA_OIDC_JWKS_URL`: HTTPS JWKS endpoint for the issuer's signing keys.
- `NOVA_CLOUD_ACCESS_TOKEN`: development-only shared token; accepted only when OIDC is not configured and `NOVA_ENV` is not production.
- `AI_GATEWAY_API_KEY`: a Vercel AI Gateway key. Keep it server-side only.
- `NOVA_MODEL`: a currently supported Gateway model identifier (provider/model format).
- `NOVA_SEARCH_URL`: base HTTPS URL of the trusted SearXNG instance used for public research.
- `NOVA_TASK_DB_PATH`: absolute path to the private, persistent SQLite task-ledger and worker-queue database.
- `NOVA_WORKER_TOKEN`: high-entropy worker-only shared secret (at least 32 characters); never place this in the desktop application.
- `NOVA_WORKSPACE_DB_PATH`: absolute path to the private, persistent SQLite project-manifest database.
- `NOVA_WORKER_ID` (optional): stable worker identifier; defaults to a hostname-derived identifier.
- `NOVA_WORKER_POLL_SECONDS` (optional): idle queue polling interval from 1 to 60 seconds; defaults to 3.

Never commit real values to Git or put the Gateway key in the desktop application. Configure both SQLite paths on private persistent storage; the service creates the database files and parent directories. Use a unique high-entropy access token and rotate it if exposed. The OIDC validator is only an authentication foundation. The desktop sign-in/PKCE flow, refresh-token lifecycle, account linking and user revocation controls are not implemented; do not distribute this preview broadly.

### Optional Firebase Authentication

The existing OIDC/JWKS validator can be configured to accept Firebase Authentication ID tokens without adding a Firebase Admin SDK dependency to the API. For a Firebase project whose ID is `YOUR_FIREBASE_PROJECT_ID`, configure:

- `NOVA_OIDC_ISSUER=https://securetoken.google.com/YOUR_FIREBASE_PROJECT_ID`
- `NOVA_OIDC_AUDIENCE=YOUR_FIREBASE_PROJECT_ID`
- `NOVA_OIDC_JWKS_URL=https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com`

The desktop/client must obtain a Firebase **ID token** through Firebase Authentication and send it as the bearer token. This is an optional identity-provider configuration, not a Firebase database integration. Before production use, add recent-authentication checks for sensitive account operations, test key rotation and revocation behavior, and complete NOVA's desktop PKCE/session lifecycle. Never ship a Firebase service-account private key in NOVA's desktop installer.

Public web research uses the configured SearXNG service and has no per-query Google API key requirement, but hosting and search-engine availability still depend on that service and its configured engines. Task history and project manifests use SQLite in this prototype; Firebase Authentication ID-token validation is supported through the OIDC/JWKS configuration above, but the desktop sign-in flow is not connected and Firestore is not wired in. A Firestore migration would require a deliberate storage adapter, transaction model and security-rules design. Public search results are not private Google account access. AI Gateway requests may incur model-provider charges. An account holder must approve and configure billing before enabling live inference. Set provider/model budgets and usage alerts in the hosting/provider dashboards.

## Run locally for development

Requires Python 3.11 or newer.

```powershell
cd cloud
py -3.12 -m venv .venv
.venv\\Scripts\\Activate.ps1
python -m pip install -r requirements.txt
$env:NOVA_ENV = "development"
$env:NOVA_CLOUD_ACCESS_TOKEN = "replace-with-a-long-random-development-token"
$env:AI_GATEWAY_API_KEY = "set-only-in-your-private-shell"
$env:NOVA_MODEL = "provider/model-from-the-current-gateway-catalog"
uvicorn nova_cloud.app:app --host 127.0.0.1 --port 8765
```

Health check: `GET http://127.0.0.1:8765/health`.

Authenticated chat: `POST /v1/chat` with a JSON body:

```json
{
  "messages": [
    {"role": "user", "content": "Hello, NOVA."}
  ]
}
```

The response is an SSE stream with `delta`, `done`, or `error` events.

Artifact generation: `POST /v1/artifacts/presentation`, `/document`, `/spreadsheet`, or `/pdf`. Send the corresponding bounded JSON specification and use the returned attachment as a download. This API does not persist files or execute user code.

Task ledger: set `NOVA_TASK_DB_PATH` to an absolute private path before using task endpoints. A trusted client can submit a validated proposal to `POST /v1/tasks/{id}/plan`, display the returned plan and hash, then send that exact hash to `POST /v1/tasks/{id}/approve` after user approval. To run the current worker locally, configure `NOVA_WORKER_TOKEN`, `NOVA_TASK_DB_PATH` and `NOVA_WORKSPACE_DB_PATH` in the worker environment, then run `python -m nova_cloud.worker_service` from `cloud/`. The API and worker must share the same private, durable task database; the worker also needs access to the private workspace database. The worker polls every 3 seconds by default and renews a task lease every 20 seconds during an active step. It only creates the approved starter-project files; it does not execute them. Worker API endpoints require `X-NOVA-Worker-Token` and the separate `NOVA_WORKER_TOKEN` secret. Project manifests: set `NOVA_WORKSPACE_DB_PATH` before using `/v1/projects`. Create a deterministic starter project with `POST /v1/projects/scaffold` and download an owned project with `GET /v1/projects/{id}/download`; it returns a private ZIP attachment generated in memory. Public research: set `NOVA_SEARCH_URL` to a trusted HTTPS SearXNG base URL before calling `/v1/research`.

Authenticated task planning: `POST /v1/plan` with `{"task":"Create a PowerPoint about the water cycle."}`. The service returns a maximum of 12 proposed steps. NOVA's cloud service assigns approval requirements and execution zones using server-owned policy; the endpoint does not run any step.

## Tests

```powershell
$env:PYTHONPATH = "."
python -m pytest -q
```

## Deployment notes

Deploy this folder as a Python ASGI service on a host that supports long-lived HTTP streaming. Configure the required authentication and AI Gateway environment variables above in the host dashboard, not in Git. Before exposing it to real users, complete the desktop OIDC sign-in/PKCE flow, refresh-token lifecycle, user revocation, isolated coding sandbox, per-worker credentials/rotation, quotas, rate limiting, origin/network restrictions where applicable, monitoring, data-retention controls and an incident-response process. The current worker is only suitable for its registered deterministic scaffold handler; do not add code execution or broader capabilities until the sandbox and tool allowlist have been independently reviewed. Use private persistent volumes for both SQLite paths; do not use ephemeral serverless storage for task or project records. The first release should use private preview access only.

## Continuous integration

GitHub Actions runs the cloud API test suite independently when files under this folder change. A green test run validates the API contract and basic authentication behavior; it does not mean a cloud deployment or live model request has been provisioned.
