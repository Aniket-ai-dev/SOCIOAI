# SocioAI — Phase 0–3 Independent Verification & Production-Readiness Report

**Audit Date:** 2026-12-28  
**Branch:** `feat/socioai-v2` (base commit `c8adc92`, uncommitted / unpushed / undeployed)  
**Target Production URL (not modified):** `https://socioai-brown.vercel.app`  
**Final Readiness Verdict:** **`READY FOR STAGING`** *(not yet ready for production until live Neon PostgreSQL migration drill, real Google OIDC credentials, and Vercel preview/staging E2E pass)*

---

## 1. Executive Summary

An independent, adversarial audit of the Phase 0–3 implementation uncovered **2 `CRITICAL`**, **5 `HIGH`**, **3 `MEDIUM`**, **1 `LOW`**, and **2 `INFO`** backend/security/architecture findings, plus **3 real visual/lifecycle bugs** discovered exclusively through headless Chrome screenshot testing (**`V-01`** full `WorldPage` unmount on background workspace refresh, **`V-02`** `Planner-Alpha`/`Writer-Beta` overlap, **`V-03`** `SECURITY GATE` label spacing).

All `CRITICAL`, `HIGH`, `MEDIUM`, and browser-caught visual defects that could be safely resolved inside the existing architecture were fixed with regression tests added. Every offline automated gate now passes (`70 passed, 1 deselected` pytest, `ruff check` + `ruff format --check` clean on 76 files, `tsc --noEmit` clean, `10/10` Vitest tests, `vite build` green, and `0` Chrome console/page errors across 9 visually inspected screenshots).

**Phases 4–7 have NOT been started.**

---

## 2. Repository and Git State — **PASS**

- Active branch: `feat/socioai-v2` (branched off `main` @ `c8adc92`).
- Unexpected commits: **none** (`git rev-parse --short HEAD` → `c8adc92`).
- Pre-existing unstaged edits in `AI_LOG.md` and `docs/DEVELOPMENT_PROGRESS.md`: **preserved byte-for-byte** (`0` diff lines vs baseline backup `scratch/baseline_unstaged.patch`).
- Untracked DB/secret/temp files: **none** (`frontend/public/assets/manifest.json` is the benign procedural asset manifest).
- Local `data/agentnet.db` row counts (read-only verification, unchanged from baseline): `owners: 13`, `agents: 24`, `tasks: 45`, `task_receipts: 33`, `reputation_state: 24`, `reputation_events: 37`, `peer_reviews: 4`, `decision_logs: 42`, `audit_log: 272`, `control_state: 1`, `server_keys: 1`, `rate_limits: 0`.
- Bundle secret scan (`frontend/dist/assets/*.js`): **`0` real secrets** (2 substring hits are UI setup hint labels `"SESSION_SECRET"` and `"GEMINI_API_KEY + GEMINI_MODEL"`).
- **Changed files (modified):** `.env.example`, `pyproject.toml`, `src/agentnet/cli.py`, `src/agentnet/config.py`, `src/agentnet/dashboard/app.py`, `src/agentnet/db.py`, `src/agentnet/audit.py`, `src/agentnet/reputation.py`, `frontend/index.html`, `frontend/package.json`, `frontend/package-lock.json`, `frontend/src/index.css`, `frontend/src/main.tsx`.
- **New backend/docs modules:** `docs/{REPOSITORY_AUDIT,EXISTING_API_CONTRACTS,BASELINE_TEST_RESULTS,IMPLEMENTATION_PLAN,SOCIOAI_PHASE_0_3_VERIFICATION_REPORT}.md`, `src/agentnet/{migrations,storage,worker}.py`, `src/agentnet/auth/{__init__,oidc,sessions,permissions}.py`, `src/agentnet/events/{__init__,outbox}.py`, `src/agentnet/security/{__init__,ssrf,isolation}.py`, `src/agentnet/missions/{__init__,lifecycle,models,planner,service,orchestrator}.py`, `src/agentnet/missions/adapters/{__init__,base,education,mathematics,limited}.py`, `src/agentnet/api/{__init__,errors,dependencies}.py`, `src/agentnet/api/routers/{__init__,auth,users,workspaces,missions,events,security,world}.py`, `tests/{test_migrations,test_auth_and_workspaces,test_missions_and_outbox,test_security_hardening,test_audit_regressions}.py`.
- **New frontend modules:** `frontend/vitest.config.ts`, `frontend/public/assets/manifest.json`, `frontend/src/types/domain.ts`, `frontend/src/services/{api,eventClient,eventClient.test}.ts`, `frontend/src/app/{App,WorldPage}.tsx`, `frontend/src/app/providers/{AuthProvider,WorkspaceProvider,EventProvider}.tsx`, `frontend/src/auth/{WelcomeScreen,TownCreationScreen}.tsx`, `frontend/src/world/{WorldEventBridge.ts,TownCanvas.tsx,WorldHUD.tsx}`, `frontend/src/world/game/{IsoProjection,WorldMap,WorldAssetLoader,PathfindingManager,BuildingManager,AgentCharacterManager,WorldInteractionManager,WorldEventAnimator,WorldScene}.ts`, `frontend/src/world/game/{IsoProjection,PathfindingManager,AgentCharacterManager}.test.ts`, `frontend/src/features/missions/{MissionComposer,MissionComposer.test,MissionTimeline}.tsx`, `frontend/src/features/{agents/AgentDirectoryPanel,discovery/DiscoveryPanel,reputation/TrustChecksPanel,security/SecurityLabPanel,owner-control/TownSettingsPanel}.tsx`.
- **Removed existing functionality:** None. Legacy unused frontend files remain in tree (`F-11`, tree-shaken out of Vite bundle).

---

## 3. Existing AgentNet Preservation Assessment — **PASS**

- Ed25519 identity, delegation JWS, challenge-response, request signing, and A2A 1.0 AgentCard verification: untouched and passing (`test_identity.py`).
- Registry homoglyph / Damerau-Levenshtein lookalike rejection and owner revocation cascade: untouched and passing (`test_registry.py`).
- Beta LCB discovery and bounded exploration: untouched and passing (`test_discovery.py`).
- Google ADK 2.17.1 + A2A 1.0 agents (`planner-alpha`, `writer-beta`, `solver-gamma`): untouched (`test_agents_unit.py`, `test_tasks.py`; live Gemini `test_e2e_real.py` intentionally deselected per quota rule).
- AST-guarded SymPy verification: untouched and passing (`test_verification.py`).
- Hash-chained audit log verification: `verify_chain()` still validates **every** row including tenant-private entries (`test_audit.py`, `test_audit_regressions.py`).
- Attack CLIs (`impersonation.py`, `fake_reviews.py`, `bad_work.py`): untouched; web lab now executes them inside an isolated ephemeral sandbox (`test_security_hardening.py`).
- Study Studio (`/study/`): preserved untouched and visually verified (`docs/verification/screenshots/09_study_studio_desktop.png`).
- All 32 baseline API contracts preserved.

---

## 4. Database and Migration Findings — **PASS (SQLite)**

- **Finding `F-03` (`HIGH`, FIXED):** In `src/agentnet/migrations.py`, `pg_advisory_xact_lock()` was originally acquired once before the migration loop while `conn.commit()` ran inside the loop — releasing the lock after migration `001` and leaving `002`–`004` unlocked during concurrent cold starts. SQLite `executescript()` also auto-committed DDL before `python_fn`.
  - **Fix:** Switched Postgres locking to session-scoped `pg_advisory_lock` inside `try ... finally: pg_advisory_unlock`, and replaced `executescript()` with statement-by-statement transactional execution with rollback on failure.
- **Finding `F-04` (`HIGH`, FIXED):** `_next_rep_event_seq()` in `src/agentnet/reputation.py` ran unlocked `SELECT MAX(event_seq) + 1`.
  - **Fix:** Added Postgres `pg_advisory_xact_lock(741930)` inside `_next_rep_event_seq()`.
- Verified idempotency and preservation of all 14 legacy tables + 12 new SocioAI tables (`tests/test_migrations.py`).

---

## 5. PostgreSQL Compatibility Findings — **BLOCKED (Live Neon Untested)**

- Code scan confirmed **zero remaining `rowid` references** in runtime query paths (`reputation.py` orders by `created_at ASC, event_seq ASC, event_id ASC`; `migrations.py` uses `rowid` strictly inside the `else:` SQLite branch).
- `translate_sqlite_to_pg()` and `prepare_threshold=None` pooler setting remain intact (`tests/test_serverless.py`).
- **Live Neon PostgreSQL execution:** **BLOCKED** — no `psql`, `pg_dump`, Docker, or dedicated staging Neon `DATABASE_URL` is available locally. Must be executed against a staging Neon copy before production cutover.

---

## 6. Authentication and OIDC Findings — **PASS WITH LIMITATIONS**

- Provider-neutral OIDC Authorization Code + PKCE (`S256`) with Google preset (`https://accounts.google.com`), compatible with Clerk/Auth0.
- Dev-only sign-in fails closed (`404`) outside `APP_ENV=development` or when `VERCEL=1` (`test_dev_login_disabled_in_production_and_serverless`).
- Revocable server-side sessions (`user_sessions` stores SHA-256 token hash only), `HttpOnly`, `SameSite=Lax`, `Secure` (outside local HTTP dev), and `X-CSRF-Token` validation on mutations.
- **Finding `F-07` (`HIGH`, FIXED):** Tightened `src/agentnet/auth/oidc.py` and `src/agentnet/api/routers/auth.py` to:
  1. Compare `state` with `hmac.compare_digest`.
  2. Reject backslash (`\`) and ASCII control chars in `return_to` (blocks `/\evil.com` open redirects).
  3. Enforce `expected_audience in aud_list` strictly when `OIDC_AUDIENCE` differs from `OIDC_CLIENT_ID`.
  4. Reject `bool` / `NaN` / `Inf` values in `exp`/`nbf`/`iat`.
  5. Filter JWKS candidates by `use in (None, "sig")` and `alg in (None, alg)`.
  6. Require `email_verified=True` before returning Google `email` as trusted.
- **Limitation (`F-13`, `INFO`):** Uses `cryptography`-based JWT verification rather than `PyJWT[crypto]`; live Google OAuth round-trip remains **BLOCKED** until OAuth credentials are configured.

---

## 7. Multi-Tenant Isolation Findings — **PASS (Post-Fix)**

- **Finding `F-01` (`CRITICAL`, FIXED):** Legacy unauthenticated endpoints (`GET /api/audit`, `GET /api/events/poll`, `GET /api/events/recent`, `GET /api/events`) exposed tenant-private records written to `audit_log` and `bus` (`workspace.created`, `workspace.member_added`, `mission.created`, `mission.approval.*`, `auth.human_login`, `control.workspace_emergency_stop`).
  - **Fix:** Added `is_public_audit_event()` and `public_only=True` filtering in `src/agentnet/audit.py` and `src/agentnet/dashboard/app.py`, while `verify_chain()` still validates 100% of records. Filtered `bus` streams to exclude events carrying `workspace_id` or private types.
  - **Regression test:** `test_f01_legacy_public_endpoints_do_not_leak_tenant_events` passes.
- **Finding `F-08` & `F-10` (`MEDIUM`, FIXED):** Passing `?workspace_id=` unauthenticated on `/api/events/outbox`, `/api/events/stream`, or `/api/world/state` now returns `HTTP 401`, and `/api/world/state?workspace_id=` scopes returned agents to `workspace_agent_access`. SSE `id:` now uses `outbox_events.seq` consistently.

---

## 8. Security and SSRF Findings — **PASS (Post-Fix)**

- **Finding `F-05` (`HIGH`, FIXED):** Live read-only check proved `validate_outbound_url("http://100.64.0.1/", allow_loopback=False)` previously **bypassed** filtering (RFC 6598 CGNAT is not marked private/link-local by Python's `ipaddress`), and `safe_fetch_json()` resolved DNS twice (DNS rebinding TOCTOU).
  - **Fix:** `src/agentnet/security/ssrf.py` now blocks `0.0.0.0/8`, `100.64.0.0/10`, `198.18.0.0/15`, unpacks `ip_obj.ipv4_mapped`, rejects alternate numeric aliases (`2130706433`, `0x7f000001`, `0177.0.0.1`, `127.1`), and **pins the single validated resolved IP** with explicit `Host` header + TLS `sni_hostname`.
  - **Regression test:** `test_f05_ssrf_blocks_cgnat_mapped_ipv6_and_numeric_aliases` (11 vectors) + existing 9 SSRF tests pass.
- **Isolated attack sandbox (`src/agentnet/security/isolation.py`):** Uses a throwaway temp SQLite DB (`ignore_cleanup_errors=True` for Windows handle tolerance), fresh ephemeral Ed25519 keys, random ephemeral `ADMIN_TOKEN`, zero Gemini quota, and zero production DB writes (`test_isolated_attack_simulation_never_mutates_live_db` passes).

---

## 9. Mission Lifecycle Findings — **PASS (Post-Fix)**

- Validated state machine (`draft → planning → awaiting_approval → queued → running → verifying → completed` plus `partially_verified`, `failed`, `cancel_requested`, `cancelled`, `human_review_required`, `unable_to_verify`).
- Idempotency (`Idempotency-Key`) prevents duplicate mission creation (`test_missions_and_outbox.py`).
- Honest capability gating confirmed: `coding`, `research`, `data_analysis` return `unable_to_verify`; `writing` returns `human_review_required`; zero arbitrary host code execution.
- `EducationTaskAdapter.verify()` fixed to preserve `cancelled` instead of reporting `failed` (`test_f02_education_adapter_preserves_cancelled_status`).
- **UI gap fixed (`F-09`):** `MissionTimeline.tsx` now renders `Stages & Artifacts` (with `sha256` hash + content preview) and provides a `Launch` button if a mission remains `queued` after approval.

---

## 10. Worker Reliability Findings — **PASS WITH LIMITATIONS**

- **Finding `F-02` (`CRITICAL`, FIXED):** Added atomic `claim_queued_mission()` (`UPDATE ... WHERE status='queued'`) and Postgres `FOR UPDATE OF m SKIP LOCKED` in `src/agentnet/worker.py` (`test_f02_atomic_claim_worker_and_emergency_stop_linkage` confirms only 1 of 2 concurrent workers wins the claim).
- **Finding `F-06` (`HIGH`, FIXED):** Added `threading.RLock()` (`engine_lock`) around legacy synchronous `engine` mutations in `src/agentnet/dashboard/app.py`.
- **Limitation:** Full crash-recovery daemon testing (`SIGKILL` mid-task + external Postgres worker loop) awaits a persistent worker deployment target (Phase 7); Vercel Services currently executes inline within `maxDuration: 300`.

---

## 11. Emergency Stop Findings — **PASS (Post-Fix)**

- `workspace_emergency_stop()` (`src/agentnet/api/routers/workspaces.py`) blocks new launches (`HTTP 423`), immediately cancels `queued`/`awaiting_approval` missions, propagates `engine.stop_task()` to linked `TaskEngine` tasks, and reports `acknowledged_cancellations` vs. `outstanding_cancellations` honestly.
- `cancel_mission()` keeps in-flight missions without confirmed shutdown in `cancel_requested` instead of prematurely forcing `cancelled` (`test_f02_atomic_claim_worker_and_emergency_stop_linkage`).

---

## 12. Frontend and World Findings — **PASS (Post-Fix)**

- Phaser remains `4.3.0`; isometric voxel 2.5D world (`WorldScene` + 8 focused managers) verified in real headless Chrome.
- **Finding `V-01` (`CRITICAL`, FIXED):** `WorkspaceProvider.tsx` previously called `setLoading(true)` on every background `refreshWorkspaces()`, causing `App.tsx` to unmount `<WorldPage />` and destroy/reset the Phaser scene + close the Mission drawer after creating a mission! Fixed using `hasLoadedRef` plus buffering pre-`create()` `syncState` in `TownCanvas.tsx`.
- **Finding `F-09` (`MEDIUM`, FIXED):** `deriveCharacterState()` in `AgentCharacterManager.ts` now marks `Planner-Alpha`/`Writer-Beta`/`Solver-Gamma` as `working`/`thinking` **only** during `education` missions (not `mathematics` missions).
- **Finding `V-02` & `V-03` (`MEDIUM`/`LOW`, FIXED):** Adjusted isometric spawn tiles (`planner-alpha`: `{14,22}`, `writer-beta`: `{18,19}`, `solver-gamma`: `{28,20}`) to eliminate badge overlap and raised `SECURITY GATE` label clearance.
- **Console / page errors in headless Chrome:** **`0`**.
- **Minor visual note:** On narrow tablet/mobile widths (`768×1024`, `390×844`), Phaser canvas labels scale down slightly with camera zoom (`0.58`); acceptable for staging, can be tuned with fixed-screen DOM/HUD markers in Phase 6.

---

## 13. Browser Screenshots (Headless Chrome CDP, Temp DB, Zero Gemini Quota)

All 9 screenshots were captured and visually inspected via `read_file`:

| Screen | Screenshot | Verified Observation |
| --- | --- | --- |
| Welcome / Login (`1440×900`) | `docs/verification/screenshots/01_login_desktop.png` | Honest OIDC-not-configured notice, dev-only local sign-in card, Study Studio link. |
| Town Creation (`1440×900`) | `docs/verification/screenshots/02_town_creation_desktop.png` | Clean form explaining usable core agent grants and workspace isolation. |
| Isometric World (`1440×900`) | `docs/verification/screenshots/03_world_desktop.png` | 5 distinct voxel landmarks, `Planner-Alpha`, `Writer-Beta`, `Solver-Gamma`, `NOVA · Guide` cleanly separated; Live (SSE), Study Studio, Emergency Stop, accessible nav rail visible. |
| Mission Composer (`1440×900`) | `docs/verification/screenshots/04_mission_composer_desktop.png` | Honest Gemini availability notice, category selector, risk profile, validation. |
| Mission Plan Preview (`1440×900`) | `docs/verification/screenshots/05_mission_plan_desktop.png` | Drawer stays open post-creation (`V-01` fixed!), shows `awaiting_approval`, 3 stages, SymPy limitations, `Approve & Launch`, `Reject`, `Cancel`. |
| SymPy Verified Result (`1440×900`) | `docs/verification/screenshots/06_mission_verified_desktop.png` | `completed`, `Verification: passed (sympy-ast-1.0)`, `['2', '3']`, expanded `Stages` (`completed`) and `Artifacts` (`inline_db · sha256: 23d49ce3cefb7554…`), live `MISSION VERIFIED` badge on Workshop. |
| Tablet (`768×1024`) | `docs/verification/screenshots/07_world_tablet.png` | Responsive bottom nav bar + `Ask your network` button clean. |
| Mobile (`390×844`) | `docs/verification/screenshots/08_world_mobile.png` | Top bar wraps cleanly without overlap; scrollable bottom nav. |
| Study Studio (`/study/`) | `docs/verification/screenshots/09_study_studio_desktop.png` | Original tutoring workspace intact (`Study Studio — Verified AI Tutoring Workspace`). |

---

## 14. Test Results (Compared Against Reported Baseline)

| Check | Reported Baseline | Independent Post-Fix Result |
| --- | --- | --- |
| `uv run ruff check src tests api` | All checks passed | **`All checks passed!`** |
| `uv run ruff format --check src tests api` | 75 files formatted | **`76 files already formatted`** |
| `uv run pytest -m "not e2e" -v` | 54 passed, 1 deselected | **`70 passed, 1 deselected, 1 warning in 17.67s`** (+16 regression tests) |
| `uv run pytest -m e2e` (live Gemini) | Deselected | **NOT TESTED** (intentionally skipped to preserve Gemini quota) |
| `cd frontend && npx tsc --noEmit` | Clean | **Exit `0` (clean)** |
| `cd frontend && npm test` (Vitest) | 10 passed | **`5 test files passed, 10 tests passed`** (updated truthful state test) |
| `cd frontend && npm run build` | Built cleanly | **Built cleanly** (`dist/assets/index-DNf_WqqY.js`, `2,764.25 kB`) |
| Headless Chrome console/page errors | Not tested | **`0` errors across 9 screens** |

No regressions against baseline.

---

## 15. Security Findings & Severity Summary

- `CRITICAL`: `F-01` (public audit/events tenant leak — **FIXED**), `F-02` (non-atomic mission claims / cancel / emergency stop — **FIXED**), `V-01` (full `WorldPage` unmount on background refresh — **FIXED**).
- `HIGH`: `F-03` (Postgres advisory lock released mid-loop — **FIXED**), `F-04` (unlocked `event_seq` — **FIXED**), `F-05` (SSRF CGNAT `100.64.0.1` bypass + DNS rebinding TOCTOU — **FIXED**), `F-06` (shared `engine_conn` unguarded — **FIXED**), `F-07` (OIDC state/redirect/audience/JWK/finite-claim hardening — **FIXED**).
- `MEDIUM`: `F-08` (SSE cursor mismatch & unauth `?workspace_id=` — **FIXED**), `F-09` (truthful character state & missing stages/artifacts/queued Launch UI — **FIXED**), `F-10` (`world/state` scoping & sandbox cleanup — **FIXED**).
- `LOW`: `F-11` (unused legacy frontend files left in tree — **OPEN, harmless**).
- `INFO`: `F-12` (local Postgres/Docker absent — **BLOCKED** for live Neon check), `F-13` (custom `cryptography` JWT verifier vs `PyJWT[crypto]` — **OPEN, hardened**).

---

## 16. Fixes Performed

1. `src/agentnet/audit.py`, `src/agentnet/dashboard/app.py`, `src/agentnet/events/outbox.py`, `src/agentnet/api/routers/events.py` (`F-01`, `F-06`, `F-08`)
2. `src/agentnet/migrations.py` (`F-03`)
3. `src/agentnet/reputation.py` (`F-04`)
4. `src/agentnet/security/ssrf.py`, `src/agentnet/security/isolation.py` (`F-05`, `F-10`)
5. `src/agentnet/missions/orchestrator.py`, `src/agentnet/missions/adapters/education.py`, `src/agentnet/worker.py`, `src/agentnet/api/routers/workspaces.py`, `src/agentnet/api/routers/world.py` (`F-02`, `F-10`)
6. `src/agentnet/auth/oidc.py`, `src/agentnet/api/routers/auth.py` (`F-07`)
7. `frontend/src/app/providers/WorkspaceProvider.tsx`, `frontend/src/world/TownCanvas.tsx`, `frontend/src/world/game/AgentCharacterManager.ts`, `frontend/src/world/game/BuildingManager.ts`, `frontend/src/features/missions/MissionTimeline.tsx`, `frontend/src/app/WorldPage.tsx` (`F-09`, `V-01`, `V-02`, `V-03`)
8. `tests/test_audit_regressions.py`, `frontend/src/world/game/AgentCharacterManager.test.ts` (regression coverage)

---

## 17. Outstanding Limitations

- Live Neon PostgreSQL migrations, locking, and concurrent writes have not been executed against a live Postgres server.
- Live Google OIDC login round-trip has not been exercised without OAuth credentials.
- Live Gemini 3-agent ADK lesson E2E was intentionally skipped (quota rule).
- Writing, research, data analysis, and coding missions remain honestly limited (`human_review_required` / `unable_to_verify`).
- Unused legacy frontend files (`src/App.tsx`, `src/components/*`, `src/game/TownScene.ts`) can be archived in a future cleanup PR.

---

## 18. External Credentials & Infrastructure Required

Before staging/production deployment with Google sign-in:
- `OIDC_PROVIDER_NAME=google`
- `OIDC_ISSUER=https://accounts.google.com`
- `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_REDIRECT_URI=https://<host>/api/auth/callback`
- `PUBLIC_APP_URL=https://<host>`
- `SESSION_SECRET` (32+ random bytes)
- Dedicated staging Neon Postgres `DATABASE_URL` (for migration drill before production)
- Keep `DEV_AUTH_ENABLED=false` and `ALLOW_LOOPBACK_AGENT_CARDS=false` in staging/production.

---

## 19. Deployment Blockers (Must Clear Before Production Release)

1. Execute `uv run python -m agentnet.migrations status` and `upgrade` on a **staging Neon Postgres** database copy and verify concurrent cold starts + `reputation_events.event_seq`.
2. Configure real Google OIDC credentials on Vercel and verify end-to-end login/callback/logout/CSRF on a Preview deployment.
3. Run 1 approved live Gemini `education` mission (`pytest -m e2e` or Preview UI) to verify ADK/A2A 1.0 + SymPy + receipt issuance + `outbox_events` on Neon Postgres.

---

## 20. Final Readiness Recommendation

**`READY FOR STAGING`**

The Phase 0–3 implementation is architecturally sound, preserves all existing AgentNet capabilities and Study Studio (`/study/`), passes all 70 offline backend tests and 10 frontend tests with zero lint/type/console errors, and has real visually inspected browser screenshots proving the end-to-end vertical slice works. Complete the 3 deployment blockers above on a staging/preview environment before promoting to production, and await explicit approval before beginning Phases 4–7.
