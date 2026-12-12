# NOVA Firebase + free-first intelligence architecture

Status: implementation decision record. This is not a claim that Firebase or a model is already configured.

## Responsibilities

- Firebase Authentication: Google sign-in and identity only. Use the desktop OAuth flow with PKCE; validate state, use a loopback callback, and never embed a client secret.
- Cloud Firestore: optional sync for user-approved settings and memory metadata. Keep local SQLite as the offline source of truth. Do not sync file contents, transcripts, or microphone audio by default.
- Firebase App Check / Rules: enforce authenticated, least-privilege access for configured Firebase resources. Firestore rules must deny access by default and scope every document to the authenticated UID.
- Reasoning engine: an external free inference provider is a separate service, not Firebase Authentication. NOVA defaults to Groq's free plan (`openai/gpt-oss-120b`) and keeps Gemini 3.8 Flash and OpenRouter as configurable alternates; model availability, quotas, geographic eligibility and rate limits can change.
- Desktop execution: remains local, typed, allowlisted and independently permissioned. Firebase or a model never receives direct authority to run arbitrary shell commands.

## Free-first provider strategy

1. Prefer a configured free provider (Groq first, then Gemini, then OpenRouter) for general reasoning.
2. Use a stronger configured provider only when the user has separately configured it and its terms/cost are understood.
3. Optionally use Ollama only if the user explicitly installs a local model and the laptop has sufficient memory/thermal headroom. Do not auto-download a multi-GB model.
4. If no provider is configured or a free quota is exhausted, show a clear offline/quota message and preserve local tools. Never silently incur charges or claim unlimited inference.

## Credential handling

- AI keys are retrieved from Windows Credential Manager through Python keyring; environment variables are supported for development and CI.
- Never commit credentials, store them in QSettings/SQLite, put them in installer resources, or print them to logs.
- A desktop app cannot make a user-supplied API key truly secret from the machine's owner. Use per-user keys, least privilege, provider usage limits, and explicit consent.
- A Firebase web API key is an identifier, not an authorization boundary. Security must come from OAuth tokens, Firestore Security Rules, App Check where supported, and server-side validation.
- Never put a service-account JSON key in the desktop app.

## Firebase free-tier constraints

Firebase Spark can cover some Auth and Firestore usage within published quotas, but quotas and product eligibility vary. Cloud Functions deployment and some integrations may require a billing-enabled Blaze project. Do not enable billing or deploy a paid resource without explicit account-owner approval. Firebase alone does not provide a free, unlimited, high-quality Jarvis brain.

## Implementation status and remaining gates

- Google OAuth desktop PKCE sign-in is implemented with a system-browser flow, loopback callback, state validation and Firebase Google-provider exchange. It requires the user's Firebase Web API key and OAuth Desktop client ID.
- Firebase refresh tokens are stored in Windows Credential Manager; short-lived Firebase ID tokens are cached in memory and refreshed for NOVA Cloud requests. The cloud API must still be configured with the matching Firebase issuer, audience and JWKS URL.
- Firestore sync is not implemented; local SQLite remains the memory source of truth.
- Gemini inference remains separate from identity. Its key is stored in Windows Credential Manager and is not derived from Google sign-in.
- The Firebase sign-in flow and client integration have automated tests; end-to-end sign-in still requires testing with a real configured Firebase project and Windows Credential Manager.

## Google sign-in project setup

The desktop app's Continue with Google path uses a Google OAuth 2.0 Desktop client and Firebase Authentication's Google provider. The Firebase project owner must:

1. Create a Firebase project and enable Google as a sign-in provider in Authentication.
2. Create an OAuth 2.0 client ID of type Desktop application in the linked Google Cloud project.
3. Copy the Firebase Web API key and the Desktop client ID into NOVA when prompted.
4. Add the account as a test user if the OAuth consent screen is still in testing mode.

The app uses Authorization Code + PKCE, a random state value and a loopback-only callback. It does not use a client secret. Firebase exchanges the Google ID token and returns the Firebase user identity. The refresh token is stored in the OS credential vault. The current implementation refreshes Firebase sessions and caches short-lived ID tokens for cloud API calls. It does not yet sync Firestore data or provide a dedicated sign-out/revocation screen; do not present those features as complete.
