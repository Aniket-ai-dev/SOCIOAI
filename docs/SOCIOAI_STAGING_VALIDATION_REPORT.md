# SocioAI — Firebase Interactive Staging Validation Report

**Date:** 2026-12-28  
**Branch:** `feat/socioai-v2` (base commit `c8adc92`; uncommitted, unpushed)  
**Firebase Project:** `socioai-3c7a4` (`auth_mode: "firebase"`, `require_email_verified: true`)  
**Vercel Project:** `socioai` (`prj_GREPGzVwos8wyHcLMOAnBtmWNAx8`, Preset: `Services`, Region: `iad1`)  
**Current Preview Deployment:** `dpl_CGqHnR1jG59JFNXMQ4HB6ubrNeWZ` (`environment: "preview"`, `target: null`, `productionUrl: null`, `λ services/backend/fastapi: 74.49MB`)  
**Stable Preview Alias:** `https://socioai-staging-chakrabortyaniket901901-gmailcoms-projects.vercel.app`  
**Staging Database:** `socioai-db-staging` (`store_lDJjyLx8O22UuuJn`, Neon project `wild-bread-94166169`, migrations `001`–`005` `APPLIED`)  
**Production Deployment (UNTOUCHED):** `https://socioai-lx2jirfvd-chakrabortyaniket901901-gmailcoms-projects.vercel.app` / `https://socioai-brown.vercel.app`  
**Production Database (UNTOUCHED):** `socioai-db` (`Production` scope only)

---

## Executive Verdict

**NOT READY FOR PRODUCTION** — **READY FOR INTERACTIVE TWO-ACCOUNT STAGING TESTING.**

Every automated infrastructure, configuration, bundle-secret, Deployment Protection, live `firebase-admin` token-rejection, origin/login-CSRF, unauthenticated-endpoint, Neon migration `005`, Study Studio, and rendered live-Preview UI check **PASSED** with zero runtime errors. However, **real-account interactive browser flows** (Google sign-in, Email/Password registration + email verification + login, password reset, live cookie flags, logout/logout-all revocation, two-user workspace isolation, and human-authenticated non-Gemini mission execution) remain **`BLOCKED`** because no authorized test user credentials or remote-debugged Chrome session (`DevToolsActivePort` / port `9222`) were connected, and `socioai-db-staging` currently has `users: 0, workspaces: 0, missions: 0`. No results were fabricated.

---

## Stage 1 — Configuration & Bundle Audit

| Check | Evidence | Status |
| --- | --- | --- |
| `auth_mode` is `"firebase"` & project ID matches `socioai-3c7a4` | Live `GET /api/health` (`auth_mode: "firebase"`) & `GET /api/auth/providers` (`firebase_configured: true`, `firebase_project_id: "socioai-3c7a4"`) | **PASS** |
| Firebase Admin SDK initialized server-side | Live `POST /api/auth/session` with forged RS256 JWT returned `401 {"detail":"Invalid Firebase ID token.","code":"invalid_token"}` | **PASS** |
| Email verification enforced | `require_email_verified: true` in live `/api/auth/providers` | **PASS** |
| Public Firebase config present in frontend bundle | Live `/assets/index-B2qHZnOw.js` (`2,781,917` bytes): `socioai-3c7a4=True`, `authDomain=True`, `appId=True` | **PASS** |
| Service-account credentials server-side only | `FIREBASE_SERVICE_ACCOUNT_JSON` type=`Secret`, scope=`Preview` only. Live bundle: `BEGIN PRIVATE KEY=False`, `client_email=False`, `firebase-adminsdk=False`, `service_account=1` (UI hint text only). Local downloaded JSON deleted immediately. Repo scan found zero key JSON files. | **PASS** |
| Zero Production env vars changed | `vercel env ls --environment production` shows only original 4 vars (`AGENTNET_KEYS_JSON`, `GEMINI_MODEL`, `ADMIN_TOKEN`, `GEMINI_API_KEY`, `2h ago`) + `socioai-db` Postgres vars. Zero `FIREBASE_*` / `VITE_FIREBASE_*` in Production. | **PASS** |
| Obsolete OIDC code references | Python scan across `src/`, `frontend/src/`, `tests/`, `api/`: `(none)`. Retired `GET /api/auth/login` → `404`, `GET /api/auth/callback` → `404`. | **PASS** |
| Obsolete Preview env vars (documented, NOT removed without approval) | `OIDC_ISSUER`, `OIDC_PROVIDER_NAME`, `OIDC_REDIRECT_URI`, and `SESSION_SECRET` remain unused in Vercel `Preview` scope. Safe to remove after interactive sign-off. | **PASS** |

---

## Stage 2 — Real-Browser Authentication (Live Preview)

Headless Chrome CDP captured the live Preview UI cleanly (`CONSOLE_ERRORS: []`, `PAGE_ERRORS: []`, `/api/auth/providers: 200`, `/api/me: 401`). Real account sign-in/email flows cannot be executed by an agent without user credentials in the visible browser.

| Flow | Evidence | Status |
| --- | --- | --- |
| Live Sign In / Create Account / Reset Password UI rendering | Visually inspected screenshots under `docs/verification/staging/` (`01`–`04`), zero console/page errors | **PASS** |
| 1. Google sign-in (2 authorized Google accounts) | Requires user interaction with Google popup in visible browser (`socioai-db-staging` `users: 0`) | **BLOCKED** |
| 2. Email/password registration | Requires controlled test inbox account; UI rendered in `02_preview_firebase_register.png` | **BLOCKED** |
| 3. Email verification (link click + refresh) | Requires controlled test inbox; backend enforcement mocked-tested (`403 email_not_verified`) in [test_firebase_auth.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/tests/test_firebase_auth.py) | **BLOCKED** |
| 4. Login after verification | Depends on #3 | **BLOCKED** |
| 5. Password reset | Requires controlled test inbox; UI rendered in `03_preview_firebase_reset.png` | **BLOCKED** |
| 6. Invalid password handling | Live Firebase Auth credential error test not executed (no test account created) | **NOT TESTED** |
| 7. Duplicate registration handling | Depends on #2 (UI maps `auth/email-already-in-use`) | **NOT TESTED** |
| 8. Logout | Requires active live session; verified offline with CSRF `403`/`200` + `401` revoked in [test_auth_and_workspaces.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/tests/test_auth_and_workspaces.py) | **BLOCKED** |
| 9. Logout-all | Requires active live session; verified offline (`revoke_refresh_tokens` called + all sessions revoked) in [test_firebase_auth.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/tests/test_firebase_auth.py) | **BLOCKED** |
| 10. Session revocation | Requires active live session; verified offline in [test_firebase_auth.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/tests/test_firebase_auth.py) | **BLOCKED** |

---

## Stage 3 — Session Security

| Check | Live Preview Result | Offline Mocked Evidence | Status |
| --- | --- | --- | --- |
| Invalid Firebase token rejection | `POST /api/auth/session` forged JWT → **`401 {"code":"invalid_token"}`** | [test_firebase_auth.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/tests/test_firebase_auth.py) | **PASS** |
| Malformed Firebase token rejection | `POST /api/auth/session` malformed → **`401 {"code":"invalid_token"}`** | [test_firebase_auth.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/tests/test_firebase_auth.py) | **PASS** |
| Missing `id_token` field validation | `POST /api/auth/session` `{}` → **`422`** | — | **PASS** |
| Origin mismatch rejection (login-CSRF) | `Origin: https://evil.example` → **`403 {"detail":"Authentication Origin mismatch."}`** | [test_firebase_auth.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/tests/test_firebase_auth.py) | **PASS** |
| `Sec-Fetch-Site: cross-site` rejection | **`403 {"detail":"Cross-site authentication request rejected."}`** | [test_firebase_auth.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/tests/test_firebase_auth.py) | **PASS** |
| `dev-login` disabled in staging | `POST /api/auth/dev-login` (valid JSON) → **`404`** | [test_auth_and_workspaces.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/tests/test_auth_and_workspaces.py) | **PASS** |
| `HttpOnly`, `Secure`, `SameSite=Lax` live cookie | Requires real Firebase sign-in response | Verified `httponly; secure; samesite=lax` on HTTPS TestClient | **BLOCKED (live)** / PASS (offline) |
| Session expiration enforcement | Requires live session | Verified expired `expires_at` → `401` | **BLOCKED (live)** / PASS (offline) |
| Server-side session revocation & fixation rotation | Requires live session | Verified prior token `401` after re-login / logout / logout-all | **BLOCKED (live)** / PASS (offline) |
| CSRF rejection without token (authenticated) | Requires live session (`POST /api/auth/logout` / `POST /api/workspaces`) | Verified `403` without `X-CSRF-Token` | **BLOCKED (live)** / PASS (offline) |
| Expired Firebase token rejection | Requires real expired Firebase token | `ExpiredIdTokenError` → `401 token_expired` | **NOT TESTED (live)** / PASS (offline) |
| Disabled-account rejection | Requires real disabled Firebase account | `UserDisabledError` → `403 user_disabled` | **NOT TESTED (live)** / PASS (offline) |
| Cross-user session isolation | Requires 2 live sessions | Verified `uid-a` ≠ `uid-b`, no email auto-merge, `403` cross-tenant | **BLOCKED (live)** / PASS (offline) |

---

## Stage 4 — Workspace Isolation (Live Preview)

### Unauthenticated Rejection (`401`) — **PASS (Live)**
- `GET /api/me` → **`401`**
- `GET /api/workspaces` → **`401`**
- `POST /api/workspaces` → **`401`**
- `GET /api/workspaces/ws_fake` → **`401`**
- `GET /api/workspaces/ws_fake/agents` → **`401`**
- `GET /api/workspaces/ws_fake/missions` → **`401`**
- `GET /api/workspaces/ws_fake/missions/m_fake/artifacts` → **`401`**
- `POST /api/workspaces/ws_fake/emergency-stop` → **`401`**
- `POST /api/auth/link` → **`401`**
- `POST /api/auth/logout-all` → **`401`**
- `GET /api/events/outbox?workspace_id=ws_fake` → **`401`**
- `GET /api/world/state?workspace_id=ws_fake` → **`401`**

### Authenticated Two-User Isolation (`403`) — **BLOCKED (Live)**
- Pending two distinct real Firebase human sessions (no `ADMIN_TOKEN` substitution permitted). Verified offline in [test_firebase_auth.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/tests/test_firebase_auth.py).

---

## Stage 5 — Workspace Mission Validation (Non-Gemini)

- **Live Preview (human-authenticated session):** **`BLOCKED`** (`users: 0, workspaces: 0, missions: 0` on `socioai-db-staging`; no `ADMIN_TOKEN` used as substitute; **0 Gemini calls executed**).
- **Recommended non-Gemini live test once signed in:** Create a `writing` or `coding` mission (`HonestLimitedAdapter` — **0 Gemini calls**) through the UI (`Ask Your Network`) to validate `draft → planning → awaiting_approval → queued → running → verifying → human_review_required / unable_to_verify`, `mission_stages`, `mission_artifacts` (SHA-256), `outbox_events` replay cursor, audit chain, and cancellation/emergency-stop without spending Gemini quota.
- **Note:** Prior single approved live Gemini education task (`task_e8a039c23ed7`, `2,864` tokens, SymPy verified) remains preserved on `socioai-db-staging` and is visibly rendered in Study Studio (`04_preview_study_studio.png`).

---

## Stage 6 — Vercel Preview Deployment Protection

| Un-bypassed Public Request | HTTP | Destination / Behavior |
| --- | --- | --- |
| `GET /` | `302` | `https://vercel.com/sso-api?...` |
| `GET /api/health` | `302` | `https://vercel.com/sso-api?...` |
| `GET /api/auth/providers` | `302` | `https://vercel.com/sso-api?...` |
| `POST /api/auth/session` | `401` | Blocked before hitting FastAPI |

**Selected approach (Deployment Protection KEPT ENABLED):**
- Unlike redirect-based OIDC (`/api/auth/callback`), **Firebase Auth uses `signInWithPopup` against `socioai-3c7a4.firebaseapp.com` followed by a same-origin `fetch('/api/auth/session')`**, so no external server needs to bypass Vercel SSO on a callback URL.
- **CLI/API checks:** `vercel curl` (uses project protection bypass transparently without disabling protection).
- **Automated browser QA:** Headless Chrome CDP attaches short-lived `x-vercel-trusted-oidc-idp-token` strictly on `socioai-staging-chakrabortyaniket901901-gmailcoms-projects.vercel.app` via `Fetch.requestPaused` (never sent to external origins, never printed).
- **Interactive human testers:** Team members sign into Vercel SSO once in their browser; a second non-team Google tester can use a private **Vercel Preview Share Link**.
- **Security implication:** Preview remains private from the public internet while permitting the complete Firebase popup + session-cookie flow.

---

## Stage 7 — Browser Screenshots & Database State

Saved under `docs/verification/staging/` (all visually inspected, `0` console/page errors, zero secrets/PII):
- `01_preview_firebase_signin.png` — Live Preview Sign In screen (**Continue with Google**, Email/Password, Forgot password, Study Studio link).
- `02_preview_firebase_register.png` — Live Preview Create Account screen (Display name, Email, Password, verification hint).
- `03_preview_firebase_reset.png` — Live Preview Reset Password screen.
- `04_preview_study_studio.png` — Preserved **Study Studio (`/study/`)** live on Preview (`Saved Lessons: 1`, `Healthy · Audit OK (20)`, `gemini-3.5-flash-lite`, `Solving Quadratic Equations by Factoring` — `SymPy Math Verified`).

**`socioai-db-staging` row counts (non-sensitive):**
`owners: 3, agents: 3, tasks: 1, task_receipts: 3, reputation_events: 3, audit_log: 20, users: 0, user_identities: 0, user_sessions: 0, workspaces: 0, workspace_members: 0, missions: 0, mission_stages: 0, mission_artifacts: 0, outbox_events: 0, schema_migrations: 5`.

**Runtime logs (`vercel logs`, last 10m errors/warnings):** `recordsReturned: 0`, `hasMore: false`, `excludedIntervals: []`.

---

## Preserved Baseline Results (Prior Approved Staging Validation)

- **Neon PostgreSQL (`socioai-db-staging`, migrations `001`–`005`):** **PASS** (unpooled + pooled PgBouncer idempotency, `29/29` parity before `005` + `user_identities`, concurrent `event_seq=[1..6]`, `alphas=[2.1667..3.0]`, `outbox_events` `seq=1..8` + isolation + `UNIQUE` check, `audit_log` chain verified).
- **Single approved live Gemini education task (`task_e8a039c23ed7`):** **PASS** (`5.87 s`, `2,864` tokens, SymPy `pass`, 3 signed receipts, reputation `0.50 → 0.60`).
- **Offline regression suite (Phase D):** `ruff check` (`All checks passed!`), `ruff format --check` (`77 files already formatted`), `pytest -m "not e2e"` (`77/77` passing across full + targeted re-run), `tsc --noEmit` (`0`), `vitest` (`6` files, `12` tests passed), `vite build` (`0`).
- **Preservation:** `AI_LOG.md`, `docs/DEVELOPMENT_PROGRESS.md`, `data/agentnet.db`, `/study/`, and Production Vercel/DB remain completely untouched. No commits, pushes, merges, or Production deploys performed.

---

## Exact Steps Remaining to Clear Production-Readiness Gate

1. Open `https://socioai-staging-chakrabortyaniket901901-gmailcoms-projects.vercel.app` in your browser (sign into Vercel SSO once).
2. Execute the real-account checks in **Stage 2, 3, 4, and 5** (2 Google accounts + 1 controlled Email/Password account, invalid password, duplicate registration, email verification, password reset, `writing`/`coding` non-Gemini mission, CSRF check, logout & logout-all).
3. *(Optional)* Remove the 4 obsolete unused `Preview` env vars (`OIDC_ISSUER`, `OIDC_PROVIDER_NAME`, `OIDC_REDIRECT_URI`, `SESSION_SECRET`) once approved.
4. Reply with observations (or enable `chrome://inspect/#remote-debugging` if you want automated browser capture of the authenticated workspace & mission screens).
