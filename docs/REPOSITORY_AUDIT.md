# Repository Audit — AgentNet & Agent Town → SocioAI

**Audit Date:** 2026-12-28  
**Branch / Commit at Audit:** `main` @ `c8adc92` (`feat/socioai-v2` branched without modifying `main` or unstaged edits in `AI_LOG.md` and `docs/DEVELOPMENT_PROGRESS.md`).

## 1. Project Tree Summary

- **Root / Hosting:** `vercel.json` (Vercel Services Beta: `frontend` static + `backend` Fluid Compute `api/index.py`, `maxDuration: 300`), `pyproject.toml`, `uv.lock`, `Makefile`, `scripts/run.ps1`, `.env.example`.
- **Backend (`src/agentnet/`):**
  - Core: `config.py`, `db.py`, `identity.py`, `registry.py`, `discovery.py`, `reputation.py`, `verification.py`, `audit.py`, `ratelimit.py`, `tasks.py`, `cli.py`.
  - Agents (Google ADK 2.17.1 + A2A 1.0): `agents/{common.py, planner.py, writer.py, solver.py, roster.py}`.
  - Attacks (live public-API CLIs): `attacks/{common.py, impersonation.py, fake_reviews.py, bad_work.py}`.
  - Dashboard monolith (940 lines): `dashboard/app.py`.
- **Frontend (`frontend/`):**
  - React 18.3.1 + TypeScript 5.7.2 + Vite 6.0.7 + Tailwind v4 + **Phaser 4.3.0** + `lucide-react` + `recharts`.
  - Source: `App.tsx`, `api.ts`, `types.ts`, `narrator.ts`, `index.css`, `main.tsx`, `components/{TopHud,QuestBanner,SlideDrawer,GuidedTour,TownCanvas}.tsx`, `game/TownScene.ts` (1,248 lines, top-down orthographic 2D).
  - Preserved static app: `frontend/public/study/` served at `/study/`.
- **Tests (`tests/`):** 11 pytest files (`36` offline tests passing, `1` opt-in `@pytest.mark.e2e` live Gemini test). No frontend test runner installed at baseline.

## 2. Verified Versions

| Tool / Library | Version |
| --- | --- |
| Python | `3.12.6` (`uv 0.14.0`) |
| `fastapi` / `uvicorn` | `0.169.0` / `0.58.0` |
| `google-adk` / `a2a-sdk` / `google-genai` | `2.17.1` / `1.4.1` / `3.12.0` |
| `cryptography` / `rfc8785` / `sympy` | `51.0.1` / `0.1.4` / `1.14.0` |
| `psycopg[binary]` | `3.3.11` |
| `pytest` / `ruff` | `9.2.0` / `0.17.8` |
| `react` / `vite` / `typescript` / `tailwindcss` / `phaser` | `^18.3.1` / `^6.0.7` / `^5.7.2` / `^4.0.0` / `4.3.0` |

## 3. Existing Database Tables (14 tables, preserved untouched)

`owners`, `agents`, `challenges`, `seen_nonces`, `tasks`, `task_receipts`, `reputation_state`, `reputation_events`, `peer_reviews`, `decision_logs`, `audit_log`, `control_state`, `server_keys`, `rate_limits`.

Local `data/agentnet.db` baseline counts (read-only): `owners=13`, `agents=24`, `tasks=45`, `task_receipts=33`, `reputation_state=24`, `reputation_events=37`, `peer_reviews=4`, `decision_logs=42`, `audit_log=272`, `control_state=1`, `server_keys=1`, `rate_limits=0`.

## 4. Defects Identified at Baseline

1. **Postgres `rowid` crash (`src/agentnet/reputation.py:565`):** `ORDER BY created_at ASC, rowid ASC` fails on PostgreSQL (no `rowid`).
2. **Shared mutable DB connection (`src/agentnet/dashboard/app.py`):** One connection shared across concurrent async handlers risks interleaved commits/rollbacks.
3. **SSRF risk (`POST /api/agents/register`):** Fetching `body.endpoint_url/.well-known/agent-card.json` had no scheme/IP/metadata/redirect validation.
4. **Attack lab mutating live DB (`POST /api/lab/run-attack`):** Spawns a subprocess against `PUBLIC_BASE_URL` creating real owners/agents/tasks/audit rows in the live DB.
5. **Env precedence bug (`src/agentnet/cli.py:16`):** `_load_env()` called `load_dotenv(".env.local", override=True)` instead of `load_env_files()`.
6. **Import-time side effects (`app = create_app()`):** Module import runs DB init and agent bootstrap.
7. **Frontend refetch storm (`App.tsx`):** Calls 5 parallel REST endpoints on every single SSE/poll event.
8. **CORS credentials:** `allow_credentials=False` incompatible with HTTP-only session cookies in cross-origin dev.
9. **No versioned migrations:** Raw `CREATE TABLE IF NOT EXISTS` only.
10. **Monolithic modules:** `dashboard/app.py` (940 lines), `tasks.py` (1,016 lines), `TownScene.ts` (1,248 lines).
