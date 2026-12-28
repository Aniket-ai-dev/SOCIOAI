# Development Progress Log

Tracks only verified, actually executed milestones for **AgentNet & Agent Town** (Dumroo Hackathon 2026 — Problem 2).

---

## Milestone 0 — Environment, Spec Verification & Repo Skeleton
- **Status:** Complete (including `list-models` and live latency probe).
- **Gemini models verified with local key (`.env.local`, gitignored):**
  - `gemini-3.5-flash-lite`: OK in `1.09s` (`tokens=6`) — recommended for `GEMINI_MODEL`.
  - `gemini-3.1-flash-lite`: OK in `3.37s` (`tokens=6`).
  - `gemini-3.8-flash`: OK (`tokens=68`, `thoughts_token_count=62`) but took `7m36s`!
  - `gemini-3.6-flash`: FAIL (`504 DEADLINE_EXCEEDED` at `19.06s`).
  - `gemini-3.7-flash`: FAIL (`503 UNAVAILABLE` at `11.97s`).
- **Installed & verified:**
  - `uv 0.14.0` (`C:\Users\EXPLORER\.local\bin\uv.exe`)
  - `google-adk==2.17.1`, `a2a-sdk==1.4.1`, `google-genai==3.12.0`, `rfc8785==0.1.4`, `cryptography==51.0.1`, `sympy==1.14.0`, `fastapi==0.169.0`, `uvicorn==0.58.0`, `pytest==9.2.0`, `ruff==0.17.8`
  - Lockfile generated: `uv.lock` (74 packages installed into `.venv`).
- **SDK facts verified before coding:**
  - `a2a-sdk==1.4.1` `AgentCard`, `AgentCardSignature`, `AgentInterface`, `AgentProvider`, `AgentSkill` are **protobuf** messages (not Pydantic). Use `google.protobuf.json_format.MessageToDict` / `ParseDict`.
  - `a2a.utils.signing` uses `MessageToDict`, removes `signatures`, recursively drops empty strings/lists/dicts, canonicalizes via RFC 8785 JCS, and wraps compact JWS `{protected, signature, header}` in `AgentCardSignature`.
- **Files created:** `pyproject.toml`, `uv.lock`, `.env.example`, `.gitignore`, `Makefile`, `scripts/run.ps1`, `README.md`, `src/agentnet/__init__.py`, `src/agentnet/cli.py`, `docs/DEVELOPMENT_PROGRESS.md`, `AI_LOG.md`.

## Milestone 1 — Config, SQLite Schema, Crypto Identity & Hash-Chained Audit Log
- **Status:** Complete.
- **Files created:** `src/agentnet/config.py`, `src/agentnet/db.py`, `src/agentnet/identity.py`, `src/agentnet/audit.py`, `tests/test_identity.py`, `tests/test_audit.py`.
- **Verified:** `uv run ruff check src tests` (`All checks passed!`), `uv run ruff format --check src tests` (`8 files already formatted`), `uv run pytest tests/test_identity.py tests/test_audit.py -v` (`7 passed in 0.32s`).

## Milestone 2 — Registry, Discovery, Reputation & Safe SymPy Verification
- **Status:** Complete.
- **Files created:** `src/agentnet/registry.py`, `src/agentnet/reputation.py`, `src/agentnet/discovery.py`, `src/agentnet/verification.py`, `tests/test_registry.py`, `tests/test_reputation.py`, `tests/test_discovery.py`, `tests/test_verification.py`.
- **Verified:** `uv run ruff check src tests` (`All checks passed!`), `uv run ruff format --check src tests` (`16 files already formatted`), `uv run pytest -m "not e2e" -v` (`22 passed in 1.53s`).

## Milestone 3 — Task Engine, Kill Switches & SSE Event Bus
- **Status:** Complete.
- **Files created:** `src/agentnet/tasks.py`, `tests/test_tasks.py`.
- **Verified:** `uv run ruff check src tests` (`All checks passed!`), `uv run ruff format --check src tests` (`18 files already formatted`), `uv run pytest -m "not e2e" -v` (`25 passed in 1.95s`).

## Milestone 4 — Real Google ADK 2.x + A2A 1.0 Agents
- **Status:** Complete.
- **Files created:** `src/agentnet/agents/__init__.py`, `src/agentnet/agents/common.py`, `src/agentnet/agents/planner.py`, `src/agentnet/agents/writer.py`, `src/agentnet/agents/solver.py`, `src/agentnet/agents/roster.py`, `tests/test_agents_unit.py`.
- **Verified:** `uv run ruff check src tests` (`All checks passed!`), `uv run pytest -m "not e2e" -v` (`28 passed, 1 warning in 3.60s`), and live Starlette ASGI probe of `to_a2a()` returning HTTP `200` on `/.well-known/agent-card.json` with verified `{'alg': 'EdDSA', 'kid': 'planner-alpha', 'typ': 'JOSE'}` JWS signature.

## Milestone 5 — FastAPI Dashboard Backend, REST, SSE & A2A Mounts
- **Status:** Complete.
- **Files created/updated:** `src/agentnet/dashboard/__init__.py`, `src/agentnet/dashboard/app.py`, `src/agentnet/cli.py` (live `demo` command wired), `tests/test_api.py`.
- **Env confirmed:** `GEMINI_MODEL=gemini-3.5-flash-lite` is now set in `.env.local`.
- **Verified:** `uv run ruff check src tests` (`All checks passed!`), `uv run ruff format --check src tests` (`28 files already formatted`), `uv run pytest -m "not e2e" -v` (`30 passed, 1 warning in 4.87s`).

## Milestone 6 — Three Runnable Attack Scripts (Live Public API)
- **Status:** Complete.
- **Bug caught & fixed:** `load_env_files()` in `src/agentnet/config.py` previously used `load_dotenv(".env.local", override=True)`, overwriting explicit process env vars (`DB_PATH`, `ADMIN_TOKEN`). Switched to `dotenv_values()` merged with `os.environ.setdefault()` so process env always wins, `.env.local` overrides `.env`, and `.env` provides defaults.
- **Files created:** `src/agentnet/attacks/__init__.py`, `src/agentnet/attacks/common.py`, `src/agentnet/attacks/impersonation.py`, `src/agentnet/attacks/fake_reviews.py`, `src/agentnet/attacks/bad_work.py`.
- **Verified live against ephemeral uvicorn server on port 8765:**
  - `ruff check src tests` (`All checks passed!`), `33 files left unchanged`
  - **A1–A4 Impersonation:** `BLOCKED`, `BLOCKED`, `BLOCKED`, `BLOCKED`
  - **B1 Sybil flood (5 siblings):** `BLOCKED` (`5/5 rejected`, `0.5000 -> 0.5000`)
  - **B2 Fake review (no real task):** `BLOCKED` (`HTTP 403`, `0.5000 -> 0.5000`)
  - **B3 Colluding approved owners (4 real tasks):** `PARTLY BLOCKED` (`4/4 accepted`, review weight decayed `0.0430 -> 0.0128`, mean `0.5000 -> 0.6535`, gain `+0.1535` vs `+0.2778` undamped = `44.7%` reduction)
  - **C1–C4 Bad work / sleeper / subtle edge cases:** `BLOCKED` (`0.5000 -> 0.2500`), `BLOCKED` (`0.5000 -> 0.3077`), `BLOCKED` (`0.5000 -> 0.6667 -> 0.3636`), `BLOCKED` (`3/3` caught, `0.5000 -> 0.1379`)
  - **Audit chain:** `AUDIT OK: 98 entries verified`

## Milestone 7 — React + TypeScript + Vite + Tailwind + Phaser 4.3 "Agent Town" Frontend
- **Status:** Complete.
- **Files created:** `frontend/package.json`, `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/index.html`, `frontend/src/index.css`, `frontend/src/main.tsx`, `frontend/src/types.ts`, `frontend/src/api.ts`, `frontend/src/game/TownScene.ts`, `frontend/src/components/TownCanvas.tsx`, `frontend/src/components/InspectorPanel.tsx`, `frontend/src/App.tsx`.
- **Verified:** `npm install` (`125 packages`, `0 vulnerabilities`), `npx tsc --noEmit`, `npm run build` (`dist/index.html 0.54 kB`, `dist/assets/index-D5U_wY9c.css 16.18 kB`, `dist/assets/index-C2U1IXp6.js 2,544.35 kB`), and FastAPI SPA serve check (`GET /` → `200`, `bytes=537`).

## Milestone 8 — Real Gemini E2E, Live Demo, Attacks, Final Docs & Hygiene
- **Status:** Complete (note: browser visual inspection blocked by missing Chrome remote debugging on port `9222`).
- **Bug caught & fixed:** First live E2E run failed immediately with `a2a-sdk 1.4.1` JSON-RPC `-32009: A2A version '0.3' is not supported... Expected version '1.0'`. Added `headers={"A2A-Version": "1.0"}` in `src/agentnet/agents/common.py`.
- **Files created/updated:** `tests/test_e2e_real.py`, `README.md`, `REPORT.md`, `DEMO.md`, `docs/DEVELOPMENT_PROGRESS.md`, `AI_LOG.md`.
- **Verified:**
  - `uv run ruff check src tests` (`All checks passed!`)
  - `uv run pytest -m "not e2e" -v` (`30 passed, 1 deselected, 1 warning in 4.61s`)
  - `uv run pytest -m e2e -v -s` (`task_1b716b4731b9 completed 3230 tokens`, `1 passed, 30 deselected in 18.24s`)
  - Live `demo` on `http://127.0.0.1:8000`: `task_f8af53814620 completed`, `4724` tokens, SymPy `pass` on both equations, `planner-alpha`/`writer-beta`/`solver-gamma` moved `0.5000 -> 0.6000`
  - Live attacks A/B/C on `http://127.0.0.1:8000`: A1–A4 `BLOCKED`, B1–B2 `BLOCKED`, B3 `PARTLY BLOCKED` (`0.5000 -> 0.6535`, `44.7%` damping reduction), C1–C4 `BLOCKED`
  - Audit chain: `AUDIT OK: 109 entries verified`
  - Secret scan across repo source/docs: `SECRET_PATTERN_MATCHES=0`
- **Still incomplete / manual step:** Visual check of **Agent Town** in Chrome (browser subagent hit `ECONNREFUSED ::1:9222` / missing `DevToolsActivePort`). Server is running live at `http://127.0.0.1:8000` for direct viewing! Also note the workspace has no `.git` repo initialized yet.

## Post-M8 Polish — Playable 2D Minecraft-Style Pixel Village
- Upgraded `frontend/src/game/TownScene.ts` and `frontend/src/components/TownCanvas.tsx` from a flat diagram to a crisp procedural 2D blocky pixel-art village (`pixelArt: true`, `roundPixels: true`): 16×16 grass/cobble/water/brick/plank/tree/torch tiles, animated pond & fountain, wooden fences, blocky villager agent sprites with live XP trust bars, Creeper-style attacker bandits bounced at the South Gate, iron gate bars slamming shut on Emergency Stop, pixel burst particles, clickable building signs, and a playable **Admin Mayor** character (`WASD`/Arrows to walk with collisions, `E` to inspect nearby agent/building, mouse wheel zoom).
- Verified: `npx tsc --noEmit && npm run build` passed (`dist/assets/index-B9Ikj_0N.js`). All data/animations remain driven strictly by live DB state & SSE events.

## UI Overhaul — Full-Viewport Game, Quarantine Yard, Quest Bar & Guided Tour
- **Status:** Complete.
- **Backend:** Added admin-token-gated `POST /api/lab/run-attack` in `src/agentnet/dashboard/app.py` (spawns unmodified `agentnet.attacks.<name>` CLI subprocess via `ADMIN_TOKEN` child env, never CLI arg; tested `401` unauth & `422` invalid name in `tests/test_api.py`).
- **Frontend:** Removed permanent `InspectorPanel.tsx`; rebuilt `TownScene.ts` (`36×22` world, `QUARANTINE (+N)` yard, strict `≥ 68×56px` non-overlapping grid slots, max 4 primary sprites/building, corner `✓`/`🔒`/`!` badges, building status dots, hover tooltips, `getBuildingScreenRect()` spotlight API). Added `narrator.ts`, `TopHud.tsx`, `QuestBanner.tsx`, `GuidedTour.tsx` (5-step spotlight tour, `localStorage` + `Esc`/`Skip`), and `SlideDrawer.tsx` (closed by default, building cards + Quarantine filter + Attack Lab output).
- **Verified:** `ruff check` (`All checks passed!`), `pytest -m "not e2e" -v` (`30 passed, 1 deselected in 4.57s`), `npx tsc --noEmit && npm run build` (`dist/assets/index-2y-j91fq.js`), server restarted live on `8000` (`audit ok=true count=184`, `lab_unauth_status=401`, `has_new_bundle=True`).

## Fixes Master Pass — Full-Bleed Map, Quarantine Cleanup, Drawer Offset & Dead-Endpoint Fallback
- **Status:** Complete (note: automated Chrome check still blocked by missing `DevToolsActivePort` / `ECONNREFUSED ::1:9222`).
- **Fixes applied:**
  1. **Dead green strip killed (`TownScene.ts`, `TownCanvas.tsx`):** Switched to `Phaser.Scale.RESIZE`, removed tight `camera.setBounds(0, 0, WORLD_W, WORLD_H)` (which left-aligned the map on wide screens), added seamless full-bleed grass `tileSprite` (`WORLD_W+3200 × WORLD_H+2400`) + outer oak trees, and called `refitCamera()` on resize.
  2. **Quarantine & Solver Lab de-cluttered (`TownScene.ts`):** `MAX_QUARANTINE_SLOTS = 3`, single-row `58px` spacing, hidden individual name pills inside Quarantine, single clickable summary badge `"Quarantine · N blocked — Click"`, active slot spacing bumped to `74×58px`.
  3. **Drawer overlap fixed (`QuestBanner.tsx`, `App.tsx`):** Drawer defaults closed; when open, Quest bar shifts left (`lg:right-[456px]`) so `View Details` is never clipped; `WASD / Arrows` hint moved to bottom-left inside canvas (`bottom-16 left-3`).
  4. **3-step Top HUD (`TopHud.tsx`):** Clear labels `1. Run Task`, `2. Attack Lab`, `3. Tour`, `Inspect`, `Admin`, and separated red `STOP ALL`.
  5. **5-step Guided Tour (`GuidedTour.tsx`):** Updated step 2 to `Town Hall & South Gate`, added live window resize cutout tracking.
  6. **Dead-endpoint fallback (`config.py`, `reputation.py`, `tasks.py`, `app.py`, `attacks/`):** Added `penalty_beta_unreachable = 1.5` on `outcome="timeout"`, added `TaskEngine._select_reachable_agent()` checking live `/.well-known/agent-card.json` and falling back cleanly to the next eligible candidate while auditing & penalizing unreachable endpoints; added `--cleanup` flag + reminder to all 3 attack CLIs.
- **Verified:**
  - `ruff check src tests` (`All checks passed!`)
  - `pytest -m "not e2e" -v` (`31 passed, 1 deselected in 23.57s`, including `test_unreachable_high_lcb_agent_penalized_and_fallback_succeeds`)
  - `npx tsc --noEmit && npm run build` (`dist/assets/index-CwH2cFR6.js`)
  - Live `demo` on `http://127.0.0.1:8000`: `task_7134a1aa4865 completed`, `2,712` tokens, both equations SymPy `pass` (`x**2 - 5*x + 6 = 0` → `["2", "3"]`, `x**2 - 9 = 0` → `["-3", "3"]`), `planner-alpha`/`writer-beta`/`solver-gamma` rose `0.5998 -> 0.6362`, `AUDIT OK: 207 entries verified`. (`col-x-81f2` and `col-y-81f2` were already `revoked` in `data/agentnet.db`, so `solver-gamma` was picked directly.)

## Dual-View Restoration — Agent Town Game (`/`) + Study Studio (`/study/`)
- **Status:** Complete.
- Preserved the compiled `Study Studio` bundle in `frontend/public/study/` (rewriting asset URLs to `/study/assets/` with UTF-8 encoding) and updated `serve_spa` in `src/agentnet/dashboard/app.py` to serve subdirectory `index.html` files cleanly.
- Restored `phaser@4.3.0` and all Agent Town 2D game modules (`narrator.ts`, `TownScene.ts`, `TownCanvas.tsx`, `TopHud.tsx` with `Study Studio` link, `QuestBanner.tsx`, 8-step attack `GuidedTour.tsx`, `SlideDrawer.tsx` with `Lessons` / `Attacks & Canaries` / `All` task filters).
- Verified: `tsc --noEmit && vite build` (`index-CNNBJ6Ds.js`, `0` npm vulnerabilities), `ruff check src/agentnet/dashboard/app.py` (`All checks passed!`), and live HTTP checks confirming `/` serves `Agent Town`, `/study/` and `/study` serve `Study Studio`, and `/study/assets/index-Be_I8u6M.js` returns `HTTP 200` (`598370` bytes).

## Vercel Deployment Adaptation — Vercel Services (Beta), Postgres Adapter, Rate Limiting & Polling
- **Status:** Code complete & verified locally; live cloud deployment awaiting Vercel CLI install, login, Neon provisioning, and Secret env upload.
- **Files created:** `vercel.json` (Vercel Services Beta: `frontend` Vite static preserving `/study` + `/study/` + SPA fallback, `backend` `api/index.py` Fluid Compute `300s`), `api/index.py`, `src/agentnet/ratelimit.py`, `frontend/src/vite-env.d.ts`, `tests/test_serverless.py`.
- **Files updated:** `pyproject.toml` (`psycopg[binary]>=3.2`), `.env.example`, `.gitignore` (`.vercel`, `.vercel-keys.json`), `src/agentnet/config.py`, `src/agentnet/db.py` (dual SQLite/Postgres `CompatRow` + `?`→`%s` + `INSERT OR IGNORE`→`ON CONFLICT DO NOTHING` + `rate_limits` table), `src/agentnet/audit.py` (Postgres `pg_advisory_xact_lock` + gap-free explicit `seq`), `src/agentnet/registry.py` (`DbIntegrityError`), `src/agentnet/identity.py` (`load_or_create_keypair_from_env_or_file` failing closed when `VERCEL=1`), `src/agentnet/agents/roster.py`, `src/agentnet/cli.py` (`generate-vercel-keys`), `src/agentnet/dashboard/app.py` (self-call `ASGITransport`, `wait` default on serverless, `GET /api/events/poll`, per-IP + global rate limits, Attack Lab `--cleanup` on serverless, `serverless` flag in `/api/health`), `frontend/src/types.ts`, `frontend/src/api.ts`, `frontend/src/App.tsx` (auto SSE→`2s` polling fallback, `429` toast, admin Bearer bypass).
- **Verified:**
  - `uv sync` installed `psycopg==3.3.11`, `psycopg-binary==3.3.11`; `.venv\Lib\site-packages` total **`141.98 MB`** (< `500 MB` Python bundle limit).
  - `uv run ruff check src tests api` → `All checks passed!`
  - `uv run pytest -m "not e2e" -v` → `35 passed, 1 failed` (test owner-ID assertion typo `owner_aurora` vs `owner_aurora-edu`); fixed and re-ran `uv run pytest tests/test_serverless.py -v` → `5 passed in 6.80s` (total `36` offline tests passing).
  - `uv run pytest -m e2e -v -s` → `task_38dd2ea5308d completed 2837` (`1 passed, 36 deselected, 1 warning in 24.20s`), proving real Gemini + `ASGITransport` A2A 1.0 + JWS + SymPy work end-to-end.
  - `frontend`: `npx tsc --noEmit && npm run build` → `dist/assets/index-CZxgLxci.js` (`2,588.19 kB`), `dist/study/index.html` (`True`), `dist/study/assets/index-Be_I8u6M.js` (`598370` bytes).
  - Secret scan across `src/`, `api/`, `tests/`, `vercel.json`: `0` matches.
- **Not yet done / user actions required:** `vercel` CLI is missing locally (`npm i -g vercel`), no `.git` repo exists yet, and cloud provisioning (`vercel login`, `vercel link`, `vercel install neon`, uploading Secret env vars, `vercel --prod`) requires interactive Vercel account authentication. Note Postgres SQL path has unit-tested dialect translation, **not yet run against a live Neon Postgres instance** (first live check happens after `vercel install neon`).

## Live GitHub Push & Vercel Production Deployment
- **Status:** Complete and verified live (`READY`).
- **GitHub:** `https://github.com/Aniket-ai-dev/SOCIOAI` (`main`, root commit `854063c`, `prepare_threshold=None` pooler fix `c8adc92`).
- **Vercel Project:** `socioai` (`prj_GREPGzVwos8wyHcLMOAnBtmWNAx8`, `Framework Preset: Services`, region `iad1`, connected to `Aniket-ai-dev/SOCIOAI`).
- **Database:** Neon Postgres `socioai-db` (`free_v3` Free tier, region `iad1`, Production only, `DATABASE_URL` pooled + `prepare_threshold=None` in `src/agentnet/db.py`).
- **Environment Variables:** `GEMINI_API_KEY` (Secret), `ADMIN_TOKEN` (Secret), `AGENTNET_KEYS_JSON` (Secret, 7 Ed25519 keys, local temp file deleted), `GEMINI_MODEL=gemini-3.5-flash-lite` (Config).
- **Production URL:** `https://socioai-brown.vercel.app` (Deployment ID: `dpl_HE5xgBGAxDvRM53BDXGCc9WJCids`, build duration `44.9s`).
- **Live Verification (via `vercel curl`):**
  - `GET /` → `Agent Town — AgentNet Trust & Verification Observatory`
  - `GET /study/` and `GET /study` → `Study Studio — Verified AI Tutoring Workspace` (`index-Be_I8u6M.js` served, `599435` bytes incl. transfer output)
  - `GET /api/health` → `{"status":"ok","gemini_configured":true,"gemini_model":"gemini-3.5-flash-lite","emergency_stop":false,"agent_count":3,"task_count":0,"serverless":true}`
  - `GET /.well-known/agent-card.json` & `/agents/planner-alpha/.well-known/agent-card.json` → HTTPS URLs with EdDSA JWS signatures
  - `GET /api/events/poll?since_seq=-1` → `{"events":[],"latest_seq":6}`
  - `POST /api/control/emergency-stop` (unauth) → `{"detail":"Missing Bearer admin token."}` (401)
  - **Live 3-agent Gemini task on Vercel + Neon Postgres:** `task_467fedf84bee` `completed` in `19s` (`3519` tokens, `4` steps), both equations (`x**2 - 5*x + 6 = 0` → `["2","3"]`, `x**2 - 9*x + 20 = 0` → `["4","5"]`) SymPy `pass` + `writer_solver_agree: true`, all 3 agents moved `0.5000 -> 0.6000` (`lcb_after: 0.344`), 3 signed receipts issued.
  - `GET /api/audit/verify` (post-task) → `{"ok":true,"count":17,"head_hash":"530732b138a2b016eb9872a5be6aed5bbe56f141e654d4c9dacd8f8cfc0b6128","error_seq":null,"error_reason":null}`
  - `vercel logs -q level:error` → `0` errors returned.
- **Note for public sharing:** Vercel Authentication (`deploymentProtection: ["vercel_authentication"]`) is currently enabled on `socioai`. Turn it off for Production (or scope to Preview only) in Vercel Project Settings → Deployment Protection when ready for public visitors. Rate limiting (`3` tasks / 10 min / IP, `20` / 24h global) is already live in app code. Also note `vercel curl` added a Protection Bypass secret to the project (can be revoked anytime in settings).
