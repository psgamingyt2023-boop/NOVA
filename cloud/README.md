# NOVA Cloud v1

This folder contains the first independently deployable cloud-service component.
It is deliberately separate from the Windows desktop runtime.

## What is implemented

- FastAPI service with a public liveness endpoint.
- Bearer-token protected status and chat endpoints.
- Production OIDC/JWKS validation with issuer, audience, expiry, issued-at and subject checks.
- Static development bearer token is rejected when `NOVA_ENV=production`.
- Server-side Vercel AI Gateway adapter using the OpenAI-compatible Chat Completions API.
- Server-side-only model credentials; no provider key is sent to the desktop.
- Server-sent events (SSE) for streamed assistant text.
- An authenticated `/v1/plan` endpoint that turns a task into a bounded, typed proposal.
- Server-owned execution-zone and approval policy; the model cannot downgrade an approval requirement.
- Closed, capability-specific argument schemas; unsupported keys (including shell/script fields), missing required values, wrong types, control characters and credential-bearing form URLs are rejected.
- Bounded conversation history and request validation.
- Text-only project bundle validator with strict relative paths, secret-file and private-key exclusions, case-collision checks, and per-file/total size limits. It only validates manifests; it does not write or execute files.
- Authenticated `/v1/artifacts/{kind}` downloads for editable PPTX, DOCX, XLSX and text-first PDF files. Request bodies are streamed with a 1 MB limit; builders use bounded schemas and spreadsheet strings are forced to literal text to prevent formula injection.
- Tests for authentication, validation, configuration and health checks.

## What is not implemented yet

This is **not** the autonomous agent release. It does not yet have durable task storage, a background worker, isolated coding sandboxes, browser automation, desktop tools, artifact persistence/storage, sign-in screens/accounts, usage quotas, or billing controls. The chat endpoint cannot execute computer actions. The planner only proposes typed, schema-validated steps; it does not execute them. Do not present this service as a completed autonomous assistant.

## Configuration

Set these variables in the cloud host's encrypted environment settings:

- `NOVA_ENV=production`: enables production authentication requirements.
- `NOVA_OIDC_ISSUER`: exact issuer URL configured by the chosen identity provider.
- `NOVA_OIDC_AUDIENCE`: API audience/client resource identifier expected in access tokens.
- `NOVA_OIDC_JWKS_URL`: HTTPS JWKS endpoint for the issuer's signing keys.
- `NOVA_CLOUD_ACCESS_TOKEN`: development-only shared token; accepted only when OIDC is not configured and `NOVA_ENV` is not production.
- `AI_GATEWAY_API_KEY`: a Vercel AI Gateway key. Keep it server-side only.
- `NOVA_MODEL`: a currently supported Gateway model identifier (provider/model format).

Never commit real values to Git or put the Gateway key in the desktop application. Use a unique high-entropy access token and rotate it if exposed. The OIDC validator is only an authentication foundation. The desktop sign-in/PKCE flow, refresh-token lifecycle, account linking and user revocation controls are not implemented; do not distribute this preview broadly.

AI Gateway requests may incur model-provider charges. An account holder must approve and configure billing before enabling live inference. Set provider/model budgets and usage alerts in the hosting/provider dashboards.

## Run locally for development

Requires Python 3.11 or newer.

```powershell
cd cloud
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:NOVA_ENV = "development"
$env:NOVA_CLOUD_ACCESS_TOKEN = "replace-with-a-long-random-development-token"
$env:AI_GATEWAY_API_KEY = "set-only-in-your-private-shell"
$env:NOVA_MODEL = "provider/model-from-the-current-gateway-catalog"
uvicorn nova_cloud.app:app --host 127.0.0.1 --port 8765
```

Health check: `GET http://127.0.0.1:8765/health`.

Authenticated chat: `POST http://127.0.0.1:8765/v1/chat` with a JSON body:

```json
{
  "messages": [
    {"role": "user", "content": "Hello, NOVA."}
  ]
}
```

The response is an SSE stream with `delta`, `done`, or `error` events.

## Tests

```powershell
$env:PYTHONPATH = "."
python -m pytest -q
```

## Deployment notes

Deploy this folder as a Python ASGI service on a host that supports long-lived HTTP streaming. Configure the required authentication and AI Gateway environment variables above in the host dashboard, not in Git. Before exposing it to real users, complete the desktop OIDC sign-in/PKCE flow, refresh-token lifecycle, user revocation, durable storage/queueing, quotas, rate limiting, origin/network restrictions where applicable, monitoring, data-retention controls and an incident-response process. The first release should use private preview access only.


## Continuous integration

GitHub Actions runs the cloud API test suite independently when files under this folder change. A green test run validates the API contract and basic authentication behavior; it does not mean a cloud deployment or live model request has been provisioned.

Authenticated task planning: `POST http://127.0.0.1:8765/v1/plan` with `{"task":"Create a PowerPoint about the water cycle."}`. The service returns a maximum of 12 proposed steps. NOVA's cloud service assigns approval requirements and execution zones using server-owned policy; the endpoint does not run any step.


## Office artifact downloads

The authenticated endpoint `POST /v1/artifacts/{kind}` supports `presentation`, `document`, `spreadsheet`, and `pdf`. Send a JSON specification matching the corresponding builder schema in `nova_cloud/artifacts.py`. The response is the file itself with an attachment filename, `private, no-store` caching, and `nosniff`. Request bodies are limited to 1 MB and generated files to 25 MB. Files are generated in memory and are not retained by the service.

Example document request:

```json
{
  "title": "Study Notes",
  "sections": [
    {
      "heading": "Introduction",
      "paragraphs": ["A short introduction."],
      "bullets": ["First point", "Second point"]
    }
  ]
}
```

Use `Authorization: Bearer <access-token>` and `Content-Type: application/json`. A successful response is a binary download, not JSON. Authentication is required for every artifact type.
