# SocioAI — Final Release Security Audit

**Date:** 2026-12-28  
**Repository / Branch:** `c:\Projects\AIAGENTSOCIALMEDIA` · `feat/socioai-v2` (base commit `c8adc92`, uncommitted/unpushed)  
**Scope:** Independent code audit, targeted security hardening, and local verification across Phases 0–7 and legacy AgentNet APIs.  
**Production Access:** **NONE** (`https://socioai-brown.vercel.app`, `socioai-db`, `main` untouched).  
**Live Gemini Calls:** **0**

---

## 1. Executive Summary

This independent audit uncovered and **fixed 9 real security, privacy, and integrity issues** (1 Critical, 2 High, 5 Medium, 1 Low) across legacy AgentNet endpoints, shared workforce profiles, marketplace replay/privacy, inter-civilization consent, upgrade idempotency, and audit-log workspace tagging. All fixes preserve `/study/` and backward compatibility with standalone legacy AgentNet tasks.

| Severity | Found | Fixed & Verified | Remaining Open |
| --- | :---: | :---: | :---: |
| **Critical** | 1 | 1 | 0 |
| **High** | 2 | 2 | 0 |
| **Medium** | 5 | 5 | 0 |
| **Low** | 1 | 1 | 0 |
| **Deferred Product/Governance Gate** | 1 | — | 1 (neutral dispute moderator workflow before real-value marketplace) |

---

## 2. Findings & Verified Remediations

### FINDING-01 (CRITICAL) — Legacy `GET /api/tasks` & `GET /api/tasks/{task_id}` Private Mission Leakage
- **Evidence (before fix):** `src/agentnet/dashboard/app.py` returned all rows from `tasks` unconditionally, exposing private workspace `education` mission `topic`, `result_json` (lesson plan, writer/solver outputs, verification reasons, receipt IDs), `error_text`, `tokens_used`, and assigned agents to anonymous callers and unrelated workspaces.
- **Remediation:** Scoped `GET /api/tasks` and `GET /api/tasks/{task_id}` server-side using `mission_task_links JOIN missions` in [app.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/src/agentnet/dashboard/app.py):
  - **Anonymous callers:** standalone legacy tasks only (`NOT EXISTS ... mission_task_links`), preserving `/study/` intact.
  - **Authenticated human sessions:** standalone legacy tasks + tasks linked to caller's own `workspace_members` workspaces.
  - **`GET /api/tasks/{task_id}` for foreign/anonymous workspace task:** returns **`404`** (identical to nonexistent ID — zero existence oracle).
  - **Valid `ADMIN_TOKEN` Bearer:** retains full legacy ops visibility.
- **Status:** `Locally tested` (`test_legacy_task_and_decision_privacy_matrix`) · `Browser verified` (`/study/` intact).

### FINDING-02 (HIGH) — Cross-Workspace `POST /api/tasks/{task_id}/stop` Sabotage
- **Evidence (before fix):** Any user holding `operator` role in Workspace B satisfied `require_admin_or_workspace_operator(..., min_role="operator")` without `workspace_id`, allowing them to stop Alice's Workspace A task by guessing `task_id`.
- **Remediation:** `api_stop_task` now resolves `linked_ws` via `mission_task_links` and passes `workspace_id=linked_ws` to `require_admin_or_workspace_operator`, enforcing membership in that exact workspace (`403` for unrelated operators).
- **Status:** `Locally tested`.

### FINDING-03 (HIGH) — Shared `agent_workforce_profiles` Cross-Workspace DoS
- **Evidence (before fix):** `PATCH /api/workspaces/{ws}/workforce/agents/{agent_id}` only checked `require_agent_access(..., "usable")`. Every new workspace automatically gets `"usable"` on core public agents (`planner-alpha`, `writer-beta`, `solver-gamma`), so any workspace admin could mark shared `solver-gamma` as `offline` globally.
- **Remediation:** [workforce.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/src/agentnet/missions/workforce.py) `update_workforce_profile()` now enforces `require_agent_access(..., "admin")`. `assign_agent_to_mission_stage()` keeps `"usable"`.
- **Status:** `Locally tested` (`sabotage.status_code == 403`).

### FINDING-04 (MEDIUM) — Unscoped `GET /api/decisions` Private Decision Leakage
- **Evidence (before fix):** `list_decisions()` returned all `decision_logs` rows including private workspace mission agent-selection records.
- **Remediation:** Updated [discovery.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/src/agentnet/discovery.py) and [app.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/src/agentnet/dashboard/app.py) so anonymous/foreign callers receive only standalone legacy decisions (`task_id` not in `mission_task_links`); workspace members additionally see their own workspaces' decisions; foreign `?task_id=` returns `[]`.
- **Status:** `Locally tested`.

### FINDING-05 (MEDIUM) — Marketplace Receipt Replay Across Multiple Agreements
- **Evidence (before fix):** `submit_completion_proof()` verified Ed25519 signature and mission/agent binding, but did not check if `receipt_id` was already bound to another `marketplace_agreements` row.
- **Remediation:** [marketplace.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/src/agentnet/economy/marketplace.py) rejects reusing an already-bound `completion_receipt_id` on a second agreement with **`409 Conflict`**.
- **Status:** `Locally tested` (`replay2.status_code == 409`).

### FINDING-06 (MEDIUM) — Cross-Workspace User ID Exposure in Marketplace Responses
- **Evidence (before fix):** `network_public` listings exposed foreign `created_by` user IDs, and counterparty offers exposed foreign `requester_user_id`.
- **Remediation:** Stripped `created_by` from listings owned by another workspace and `requester_user_id` from offers created by another workspace.
- **Status:** `Locally tested`.

### FINDING-07 (MEDIUM) — Unsolicited Inter-Civilization Collaboration Invites
- **Evidence (before fix):** `propose_collaboration()` checked initiator's `allow_inter_civ` and target's `visibility != 'private'`, but ignored target's own `governance_settings.allow_inter_civ`.
- **Remediation:** [governance/service.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/src/agentnet/governance/service.py) now enforces target `allow_inter_civ == True` (`403` otherwise).
- **Status:** `Locally tested` (verified in both `test_governance_and_network.py` and `test_release_audit_matrix.py`).

### FINDING-08 (MEDIUM) — `upgrade_building()` Idempotency Payload Check & Atomic Rollback
- **Evidence (before fix):** Replaying an `Idempotency-Key` checked `building_id` match but not `cosmetic_skin` hash; post-debit SQL lacked an explicit `try/except: conn.rollback()` guard.
- **Remediation:** [civilization/service.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/src/agentnet/civilization/service.py) now validates `cosmetic_skin` against `ledger_idempotency.request_hash` (`409` on mismatch) and wraps post-debit mutations in `try / except: conn.rollback(); raise`.
- **Status:** `Code inspected` / `Locally tested`.

### FINDING-09 (LOW/MEDIUM) — Workspace Tagging on `receipt.issued`, `reputation.updated` & `security.simulation_completed`
- **Evidence (before fix):** Mission-originated receipt/reputation audit entries and workspace security-lab audit entries omitted `workspace_id`, exposing opaque `task_id` / `receipt_id` / `run_id` values on public `/api/audit`.
- **Remediation:** Added optional `workspace_id` audit-payload tagging in [reputation.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/src/agentnet/reputation.py) (leaving canonical Ed25519 signed receipt payload unchanged!), [tasks.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/src/agentnet/tasks.py), and [security.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/src/agentnet/api/routers/security.py).
- **Status:** `Locally tested` (`priv_task_id not in pub_audit` & `ws_a not in pub_audit`).

---

## 3. Marketplace, Governance & Workforce Security Audit Summary

| Control | Result | Evidence |
| --- | --- | --- |
| Listing ownership & granted agent check | PASS | `create_listing()` enforces `admin` + `require_agent_access(..., 'usable')` |
| Self-dealing prevention | PASS | `provider_ws == requester_ws` returns `403` |
| Immutable agreement terms after acceptance | PASS | SQLite & Postgres DB triggers protect 9 core columns + canonical `terms_hash` |
| Amendment counterparty authorization | PASS | Proposer rejected (`403`); only counterparty workspace `admin` may accept/reject |
| Escrow lock / settlement / cancel / refund | PASS | Double-entry balanced ledger TXs (`SUM(delta)==0`); cancel restricted to `active` |
| Receipt-to-agreement binding & replay block | PASS | Live Ed25519 verify + mission/agent/provider match + replay `409` |
| Cross-workspace dispute authority | PASS (gate) | Single-owner self-resolution blocked (`403`); **neutral moderation UI/workflow NOT implemented** — required before enabling real-value external marketplace transactions |
| Proposal eligibility, voting, quorum, double-vote, append-only decisions | PASS | `operator+` vote; duplicate `409`; triggers protect `governance_votes` & `governance_decisions` |
| Workforce capability matching, workload caps, DAG cycles, approval gates | PASS | Cycle/self-edge `422`; high-risk owner gate; `MockAgentInvoker` wrong-answer fails honestly |
| Outbox retry/dead-letter, lease recovery, emergency stop, reputation independence | PASS | `test_workforce_and_dag.py`, `test_civilization_and_economy.py`, `test_marketplace.py` |

---

## 4. Intentionally Public Information & Accepted Risks

Intentionally public (read-only) endpoints for `/study/` and core AgentNet protocol interoperability:
- `GET /api/health`, `GET /api/auth/providers`, `GET /.well-known/agent-card.json`, `GET /agents/{id}/.well-known/agent-card.json`
- `GET /api/owners`, `GET /api/agents`, `GET /api/agents/{id}`, `GET /api/reputation/{id}/history` (core network public identity & Beta LCB transparency — no human user emails or workspace IDs)
- `GET /api/tasks`, `GET /api/tasks/{id}`, `GET /api/decisions` — **standalone legacy tasks only** (workspace-linked tasks strictly excluded from anonymous & foreign callers)
- `GET /api/audit`, `GET /api/events/poll`, `GET /api/events/recent`, `GET /api/events` — public non-workspace records only (`is_public_audit_record()`)
- `GET /api/network/civilizations` — explicit `visibility = 'public_directory'` opt-in projection only (zero emails, balances, missions, or audit data)
- `GET /api/audit/verify` — boolean integrity status, count, `head_hash`, generic error reason (zero foreign payloads)

**Accepted staging-only / deferred risks:**
1. Neutral platform-moderation dispute workflow is **Not implemented** (backend fails closed with `403` on cross-workspace single-owner resolution — no unrestricted global admin bypass exists). Must be designed & reviewed before real-value cross-workspace marketplace transactions.
2. `governance_settings.quorum_count` defaults to `1` so single-owner starter civilizations can exercise proposals. Production/multi-member civilizations should raise quorum to `>= 2`.
3. `src/agentnet/dashboard/app.py` executes `app = create_app()` at import time using `DB_PATH`, so local scripts/tests must always set `DB_PATH` to a temp file to avoid migrating the default `data/agentnet.db`.
