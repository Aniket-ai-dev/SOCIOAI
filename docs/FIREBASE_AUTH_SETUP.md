# SocioAI — Firebase Authentication Setup Guide

## 1. Create or Select a Firebase Project

1. Go to the [Firebase Console](https://console.firebase.google.com/) and create a project (e.g., `socioai-staging`).
2. Keep staging and production Firebase projects separate when moving to production.

## 2. Enable Sign-In Providers

Under **Build → Authentication → Sign-in method**:

1. **Email/Password:** Enable **Email/Password** (leave Email link/passwordless off unless separately reviewed).
2. **Google:** Enable **Google**, set a support email, and save.

Under **Authentication → Settings → User account linking**:
- Select **Link accounts that use the same email** (*"One account per email address"*). Do not enable automatic merging of unverified emails.

Under **Authentication → Settings → Authorized domains**:
- Add your staging Preview alias domain (no `https://` scheme or path):
  `socioai-staging-chakrabortyaniket901901-gmailcoms-projects.vercel.app`
- Keep `localhost` for local development only if needed. Remove unused domains before production.

## 3. Register a Web App (Public Frontend Config)

Under **Project settings → General → Your apps → Add app (Web `</>`)**:
- Copy the **public** Web config fields (safe for Vite client bundles — **not** secrets):
  - `apiKey` → `VITE_FIREBASE_API_KEY`
  - `authDomain` → `VITE_FIREBASE_AUTH_DOMAIN`
  - `projectId` → `VITE_FIREBASE_PROJECT_ID`
  - `appId` → `VITE_FIREBASE_APP_ID`

## 4. Generate a Service Account Key (Backend Secret)

Under **Project settings → Service accounts → Firebase Admin SDK → Generate new private key**:
- **NEVER commit this JSON file to Git, paste it into chat, or put it in any `VITE_*` variable.**
- `.gitignore` and `.vercelignore` explicitly exclude `*firebase*adminsdk*.json`, `service-account*.json`, and `firebase-credentials*.json`.
- Convert the JSON file into a **single-line** string only inside your own local terminal/clipboard, inject it into Vercel **`Preview` scope ONLY** as a **Secret** environment variable named `FIREBASE_SERVICE_ACCOUNT_JSON`, and **delete the downloaded JSON file from disk immediately** afterward.

## 5. Environment Variables (Staging / Preview Scope ONLY)

| Variable | Scope | Type | Notes |
| --- | --- | --- | --- |
| `FIREBASE_PROJECT_ID` | `Preview` | Config | Must match `project_id` inside the service-account JSON |
| `FIREBASE_SERVICE_ACCOUNT_JSON` | `Preview` | **Secret** | Single-line service-account JSON; backend only |
| `FIREBASE_REQUIRE_EMAIL_VERIFIED` | `Preview` | Config | `true` (recommended) |
| `FIREBASE_MAX_AUTH_AGE_SECONDS` | `Preview` | Config | `300` |
| `VITE_FIREBASE_API_KEY` | `Preview` | Config | Public Firebase Web API key |
| `VITE_FIREBASE_AUTH_DOMAIN` | `Preview` | Config | `<project-id>.firebaseapp.com` |
| `VITE_FIREBASE_PROJECT_ID` | `Preview` | Config | `<project-id>` |
| `VITE_FIREBASE_APP_ID` | `Preview` | Config | Firebase Web App ID |

Example CLI commands (run interactively in your own terminal — never print secret values):

```powershell
vercel env add FIREBASE_PROJECT_ID preview --type config
vercel env add FIREBASE_REQUIRE_EMAIL_VERIFIED preview --type config --value true
vercel env add FIREBASE_MAX_AUTH_AGE_SECONDS preview --type config --value 300
vercel env add VITE_FIREBASE_API_KEY preview --type config
vercel env add VITE_FIREBASE_AUTH_DOMAIN preview --type config
vercel env add VITE_FIREBASE_PROJECT_ID preview --type config
vercel env add VITE_FIREBASE_APP_ID preview --type config
# Secret: pipe from your temporary downloaded file, then delete that file immediately!
Get-Content -Raw path\to\downloaded-key.json | vercel env add FIREBASE_SERVICE_ACCOUNT_JSON preview --type secret
Remove-Item path\to\downloaded-key.json -Force
```

## 6. Database Migration `005`

Before exercising login on a deployed Preview, apply migration `005` against `socioai-db-staging` (using `DATABASE_URL_UNPOOLED`; never Production `socioai-db`):

```powershell
uv run python -m agentnet.migrations status
uv run python -m agentnet.migrations upgrade
```

*(Migration `005` adds `users.email_verified`, `users.disabled_at`, `users.last_login_at`, and `user_identities` idempotently.)*

## 7. Local Development & CI

- **CI / automated tests:** Require **zero** Firebase credentials; `tests/test_firebase_auth.py` and `frontend/src/auth/WelcomeScreen.test.tsx` mock Firebase cleanly.
- **Local dev without Firebase:** Set `APP_ENV=development` and `DEV_AUTH_ENABLED=true` locally (`dev-login` always returns `404` on staging/production/serverless).
- **Retiring unused OIDC vars:** After Firebase Preview validation succeeds, remove obsolete `OIDC_ISSUER`, `OIDC_PROVIDER_NAME`, and `OIDC_REDIRECT_URI` from Vercel `Preview`.

## 8. Email Templates & Password Reset

Under **Authentication → Templates**:
- Confirm **Email address verification** and **Password reset** sender names/templates are active.
- Ensure the action URL points to your Firebase Auth handler (`https://<project-id>.firebaseapp.com/__/auth/action`) and check spam folders during testing.
