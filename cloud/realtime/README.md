# NOVA Realtime Voice Token Service

This is a separate, server-side Vercel Node Function project for minting short-lived AI Gateway realtime voice client secrets. It is not yet deployed or connected to the Windows desktop client.

## Endpoint

When this folder is selected as the Vercel project root, the function is:

- \`POST /api/v1/realtime/token\`

It requires a user access token in the \`Authorization: Bearer ...\` header. The function validates the token using the same OIDC issuer, audience and JWKS environment variable names as NOVA Cloud. It then mints a 10-minute client secret for the fixed model \`openai/gpt-realtime-2\`.

Only the short-lived client secret and its WebSocket URL are returned. The long-lived AI Gateway credential stays on the server. Responses are marked private/no-store.

## Required server environment

- \`NOVA_OIDC_ISSUER\`: exact HTTPS issuer URL.
- \`NOVA_OIDC_AUDIENCE\`: API audience expected in the access token.
- \`NOVA_OIDC_JWKS_URL\`: HTTPS JWKS endpoint.
- \`AI_GATEWAY_API_KEY\`: server-only AI Gateway credential.

Do not place these values in Git, the desktop app, or client-visible environment variables. The issuer, audience and JWKS values must match the identity provider selected for NOVA Cloud. The desktop PKCE sign-in/refresh/revocation flow is not implemented yet, so this service is not ready for general use.

AI Gateway realtime voice is experimental and may change. Provider usage can incur charges. The account holder must configure budgets and approve billing before deployment or live tests. Do not expose this endpoint publicly until authentication, per-user quotas/rate limiting, abuse monitoring and account revocation have been completed.

## Deploying later

Create a separate private Vercel project with this directory as its project root. Add the environment variables above in the Vercel dashboard. Do not deploy as part of this development task; hosting and billing require explicit account-holder approval.

## Local checks

\`\`\`bash
npm install
npm run typecheck
npm test
\`\`\`

The tests exercise the token handler with mocked authentication and token issuance. They do not call AI Gateway, use real credentials, or establish a live microphone session.
