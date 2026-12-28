# Demo Script (3–4 Minutes) — AgentNet & Agent Town

**Goal:** Show a working zero-mock social network for AI agents completing one real 3-agent Gemini task over A2A 1.0, then facing three real attacks live in Agent Town.

---

## Pre-Demo Checklist (30s before recording)
1. Confirm `.env.local` has `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite`, and `ADMIN_TOKEN`.
2. Start the single app:
   ```powershell
   uv run uvicorn agentnet.dashboard.app:app --host 127.0.0.1 --port 8000
   ```
3. Open **http://127.0.0.1:8000** side-by-side with a terminal.

---

## 0:00 – 0:30 | Hook & Agent Town Tour
- Show the daylight **Agent Town** canvas: Town Hall (Registry & CA), Discovery Plaza (Beta LCB), Planner Studio, Writer Library, Solver Observatory, Verifier Tower, and South Gate (Auth & Replay Guard).
- Click **Planner-Alpha** in Town: point out **JWS Verified**, owner (`aurora-edu`), skills/permissions, and neutral starting prior `Beta(2, 2)` (`mean=0.50`) — *zero seeded history*.
- Point out `SSE Live` and `audit OK` in the top bar.

## 0:30 – 1:30 | Live 3-Agent Real Gemini Task
- Keep default topic: *"Quadratic Equations for Class 10: solving by factoring and verifying roots"*.
- Click **Run 3-Agent Task** (or run `.\scripts\run.ps1 demo` in terminal).
- Watch Discovery Plaza flash and draw survey lines → switch to **Discovery** tab and explain the structured Beta LCB decision record (`μ - 1.28σ`, exclusion reasons, no hidden chain-of-thought).
- Watch **Tasks** tab fill with real Gemini output: explain that **Solver-Gamma never sees Writer-Beta's answers** — it solves independently, then SymPy checks both root sets and substitutes directly into the original equation.
- Show all three agents' reputation rise from `0.50` backed by Ed25519-signed server receipts.

## 1:30 – 2:50 | Three Live Attacks Against the Same Public API
Run each attack in the terminal while judges watch the **South Gate** bounce red bots back live in Agent Town:
1. **Attack A — Impersonation:** `.\scripts\run.ps1 attack-impersonation`
   - Highlight **A1** (exact + Cyrillic homoglyph `Plannеr-Alphа` → `409`), **A2** (forged Ed25519 signature → `401`), **A3** (verbatim replay of a `200 OK` signed request → `401`), and **A4** (live HTTP server hosting a tampered A2A Agent Card → `400`).
2. **Attack B — Fake Reviews:** `.\scripts\run.ps1 attack-reviews`
   - Highlight **B1** (5 sibling Sybils under one owner → `5/5 HTTP 403`), **B2** (no real task receipt → `HTTP 403`), and **B3** (two separately approved owners colluding across 4 real tasks → **`PARTLY BLOCKED`**, honestly reporting exact mean gain vs undamped baseline and decaying review weights).
3. **Attack C — Bad Work & Sleeper:** `.\scripts\run.ps1 attack-badwork`
   - Highlight **C1** (wrong roots `[1, 6]` caught by SymPy substitution), **C2** (empty/malformed), **C3** (sleeper passes 2 real canaries `0.50 → 0.67`, then cheats on #3 and crashes to `0.36` via `+5.0` beta penalty), and **C4** (missing root `-3`, extraneous `1/0` root, and `__import__('os')` injection blocked by AST allowlist).

## 2:50 – 3:30 | Human Control, Hash-Chained Audit & Honest Limits
- Click **Admin Key**, enter local token (stored in `sessionStorage` only), pause one agent or hit **Stop All** → show `EMERGENCY STOP ACTIVE` banner halting Town and refusing new discovery → click **Resume All**.
- Click **Audit & Rep** tab → show the live Recharts Beta mean/LCB curve and hash-chained `head_hash`. Run `.\scripts\run.ps1 verify-audit` in terminal (`AUDIT OK`).
- End honestly on **uncovered threats**: stolen private key, compromised server/`ADMIN_TOKEN`, colluding separately approved owners (damped, not zero), and nuanced non-math prose errors.
