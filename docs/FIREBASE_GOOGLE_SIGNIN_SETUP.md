# NOVA Firebase and Google Sign-In Setup

This guide is for the NOVA project owner configuring the shared Google sign-in connection.

## Important: do not put credentials in this file

This is a setup guide, not a credential store. Do not paste API keys, OAuth client IDs, OAuth client secrets, refresh tokens, or passwords into this Markdown file, source code, commits, issues, or pull-request comments.

NOVA should use one project-wide Firebase configuration. Each person who installs NOVA signs in with their own Google account; ordinary users should not create Firebase projects or enter developer credentials.

## 1. Values to collect

From the Firebase project:

- **Firebase Web API Key**: Firebase Console → Project settings → General → Your apps → NOVA Web app → SDK setup/configuration → `apiKey`.
- **Firebase Project ID**: Firebase Console → Project settings → General → Project ID.
- **Google OAuth Desktop Client ID**: Google Cloud Console → Google Auth Platform → Clients → NOVA Windows Desktop → Client ID. It ends in `.apps.googleusercontent.com`.

The Firebase Web API key and OAuth Client ID are public-client configuration identifiers, not passwords. Still, restrict the API key to the APIs NOVA needs and do not expose user tokens.

## 2. Where to enter the values in GitHub

1. Open the private repository: https://github.com/psgamingyt2023-boop/NOVA
2. Select **Settings**.
3. Under **Security**, open **Secrets and variables** → **Actions**.
4. Select the **Variables** tab (not Secrets) for these public configuration values.
5. Click **New repository variable** and add each variable exactly as shown:

| Name | Value |
|---|---|
| `NOVA_FIREBASE_API_KEY` | Firebase Web API Key (`apiKey`) |
| `NOVA_FIREBASE_PROJECT_ID` | Firebase Project ID |
| `NOVA_GOOGLE_CLIENT_ID` | Google OAuth Desktop Client ID |

6. Save each variable. Do not add quotes around the values.

**Do not create a variable for a Google OAuth client secret.** A desktop application is a public OAuth client and should use Authorization Code + PKCE. Do not put any service-account private key in the desktop application.

## 3. Current integration status

The desktop authentication module currently accepts the Firebase Web API key and OAuth Desktop Client ID as function arguments and stores the user's refresh token in the operating system credential vault.

The Windows build workflow must still be updated to read the three repository variables and package the non-secret configuration into the application. The desktop app must also read those packaged values automatically and pass them into its sign-in/session functions. Until that code change is completed and tested, adding the repository variables alone will not configure NOVA.

The Firebase Project ID is useful for project-specific cloud endpoints/configuration; it is not a substitute for the Web API key.

## 4. What NOVA users should experience

After the project owner configuration is implemented and a new installer is built:

1. User installs NOVA.
2. User chooses **Continue with Google**.
3. A browser opens for Google sign-in.
4. User chooses their own Google account and consents.
5. NOVA receives that user's Firebase session and stores its refresh token in the OS credential vault.

The installer should not ask users for the Firebase API key, Project ID, or OAuth Client ID.

## 5. Before distributing a build

- Confirm Google sign-in is enabled in Firebase Authentication.
- Confirm the OAuth consent screen and authorized test/production audience are configured appropriately.
- Confirm the Firebase API key is restricted appropriately.
- Confirm the cloud service verifies Firebase ID tokens server-side and enforces per-user authorization.
- Never trust a client-supplied user ID or email as proof of identity.
- Test sign-in, token refresh, sign-out/revocation, and a second Google account.
- Do not enable paid billing or deploy a public cloud service without the account owner's explicit approval.

## Official consoles

- Firebase: https://console.firebase.google.com/
- Google Cloud Credentials: https://console.cloud.google.com/apis/credentials
- NOVA GitHub Actions variables: https://github.com/psgamingyt2023-boop/NOVA/settings/secrets/actions
