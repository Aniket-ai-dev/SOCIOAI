# SocioAI Implementation Plan (Active Scope: Phase 0 + Phases 1–3)

This repository-local document tracks the approved first deliverable for **SocioAI — The Living Network**.

## Approved Decisions

1. **Identity Provider:** Standard OIDC Authorization Code + PKCE (`S256`), Google as the first configured preset (`https://accounts.google.com`), provider-neutral for Clerk/Auth0. Strictly zero fake production auth (dev-only login fails closed outside `APP_ENV=development` or on Vercel).
2. **Hosting:** Keep Vercel Services Beta (`vercel.json`) + Neon Postgres (`DATABASE_URL`). Serverless-compatible mission execution + standalone worker interface (`src/agentnet/worker.py` / `MissionExecutor`).
3. **Study Studio:** Preserve `frontend/public/study/` and `/study/` route untouched and linked from SocioAI.
4. **Scope Gate:** Implement **Phase 0** and **Phases 1–3** (First Vertical Slice), verify offline, then stop and report before Phases 4–7.
5. **Git Safety:** Branch `feat/socioai-v2` created from `c8adc92` without committing/pushing/deploying; pre-existing unstaged changes in `AI_LOG.md` and `docs/DEVELOPMENT_PROGRESS.md` preserved untouched.

## Phases in This Deliverable

- **Phase 0:** Audit docs, versioned dual-dialect SQLite/Postgres migrations (`src/agentnet/migrations.py`), Postgres `rowid` bug fix, per-request DB connection scoping, SSRF validation (`src/agentnet/security/ssrf.py`), isolated ephemeral attack simulation sandbox (`src/agentnet/security/isolation.py`), `cli.py` env precedence fix, config & `.env.example` updates.
- **Phase 1:** Human accounts, server-side revocable HTTP-only cookie sessions + CSRF, OIDC Auth Code + PKCE (Google preset, provider-neutral), workspaces, RBAC membership & agent access grants, modular FastAPI routers under `src/agentnet/api/` preserving all 32 baseline API routes via thin `src/agentnet/dashboard/app.py`.
- **Phase 2:** Isometric voxel-inspired 2.5D Phaser 4.3.0 world (`frontend/src/world/game/`) with `IsoProjection`, `WorldMap`, `WorldAssetLoader`, `BuildingManager`, `AgentCharacterManager`, `PathfindingManager`, `WorldInteractionManager`, `WorldEventAnimator`, `WorldScene`; starter 5 core landmarks (`Town Hall`, `Discovery Plaza`, `Workshop`, `Verification Tower`, `Security Gate`); asset manifest; React shell with Auth/Workspace/Event providers, accessible HUD, Login/Welcome/TownCreation screens, Study Studio link, reduced-motion & low-performance toggles.
- **Phase 3:** `missions`, `mission_task_links`, `mission_stages`, `mission_approvals`, `mission_artifacts`, `idempotency_keys`, and `outbox_events` migrations; validated Mission lifecycle state machine; `TaskAdapter` Protocol wrapping existing `TaskEngine` + ADK/A2A 1.0 + SymPy pipeline (`education` and `mathematics` verified; `writing`/`research`/`data_analysis`/`coding` honestly flagged with limitations and zero host code execution); `MissionExecutor` + standalone worker interface; normalized SSE/poll event client with snapshot recovery; MissionComposer, MissionPreview, MissionTimeline panels.

## Deferred Until Approval (Phases 4–7)

- **Phase 4:** Full Verification Adapters (`prose_review`, `citation_check`) & dedicated Trust Observatory / Agent Guild expanded views.
- **Phase 5:** Full Security Command Center incident management UI & resolution workflow.
- **Phase 6:** Full NOVA guided onboarding tour, separate cosmetic gamification/achievements (`world_state`, `achievements`), and expansion from 5 starter landmarks to all 9 buildings.
- **Phase 7:** External persistent worker deployment, S3/R2 object storage live integration, Neon staging migration drill, full production E2E & release checklist.
