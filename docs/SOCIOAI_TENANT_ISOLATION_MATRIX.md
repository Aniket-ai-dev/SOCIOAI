# SocioAI — Tenant Isolation Matrix

**Date:** 2026-12-28  
**Branch:** `feat/socioai-v2` (base commit `c8adc92`)  
**Method:** Code inspection + automated HTTP matrix (`test_release_audit_matrix.py`, `test_security_threat_matrix.py`, `test_trust_observatory.py`, `test_civilization_and_economy.py`, `test_marketplace.py`, `test_governance_and_network.py`, `test_auth_and_workspaces.py`, `test_firebase_auth.py`).

Legend: `Anonymous` (no cookie), `Bob (ws_b)` (valid member of Workspace B only), `Viewer (ws_a)` (read-only member of Workspace A), `Alice (ws_a owner)`, `Expired/Revoked`, `DB Constraint`.

| Domain / Endpoint | Anonymous | Bob (ws_b) | Viewer (ws_a) | Alice (ws_a owner) | Expired / Revoked | DB / FK Isolation | Verification Status |
| --- | :---: | :---: | :---: | :---: | :---: | --- | --- |
| **Civilization** (`GET/PATCH /civilization`) | `401` | `403` | `GET 200` / `PATCH 403` | `200` | `401` | `workspace_id` UNIQUE FK | Locally tested |
| **Buildings & Town** (`GET /town`, `POST /town/buildings`, `upgrade`) | `401` | `403` | `GET 200` / mut `403` | `200` | `401` | `UNIQUE(workspace_id, building_id)` + composite FK | Locally tested |
| **Agent Assignments** (`PUT /town/assignments/{id}`) | `401` | `403` | `403` | `200` | `401` | Composite FK `(workspace_id, building_id)` | Locally tested |
| **Resource Accounts** (`GET /resources`) | `401` | `403` | `200` | `200` | `401` | `UNIQUE(workspace_id, account_id)` + `CHECK >= 0` | Locally tested |
| **Ledger Entries** (`GET /resources/ledger`, `allocate`, `transfer`, `reconcile`) | `401` | `403` | `GET 200` / mut `403` | `200` | `401` | Composite FK `(workspace_id, account_id)` + append-only triggers | Locally tested |
| **Contributions & XP** (`GET/POST /contributions`, `reverse`) | `401` | `403` | `GET 200` / mut `403` | `200` | `401` | `WHERE workspace_id = ?` + server-only `verified_flag` + append-only | Locally tested |
| **Marketplace Listings** (`GET/POST /marketplace/listings`) | `401` | `403` (ws route) / sees `network_public` without `created_by` | `GET 200` / `POST 403` | `200` | `401` | Private listings hidden (`404` on offer) | Locally tested |
| **Marketplace Offers & Agreements** (`offers`, `decide`, `amendments`, `complete`, `settle`, `cancel`) | `401` | `403` (foreign ws) / `404` (guessed ID) | `403` on writes | `200` | `401` | Immutable-term trigger + receipt replay `409` + redacted `requester_user_id` | Locally tested |
| **Marketplace Disputes** (`dispute`, `resolve`) | `401` | `404` (guessed non-party) | `403` | `403` cross-ws unilateral | `401` | `authority_scope` separates `workspace` vs `platform_moderation` | Locally tested |
| **Missions** (`GET/POST /missions`, `plan`, `approve`, `launch`, `cancel`) | `401` | `403` / `404` guessed | `GET 200` / mut `403` | `200` | `401` | `WHERE workspace_id = ?` + `423` on emergency stop | Locally tested |
| **Legacy Tasks** (`GET /api/tasks`, `GET /api/tasks/{id}`, `POST /stop`) | Standalone only / `404` guessed ws task | Standalone only / `404` ws task / `403` stop | Standalone + own ws | Standalone + own ws | Same as anon | Filtered via `mission_task_links JOIN missions` | Locally tested |
| **Legacy Decisions** (`GET /api/decisions`) | Standalone only | Standalone only / `[]` for ws `task_id` | Standalone + own ws | Standalone + own ws | Same as anon | Filtered via `mission_task_links JOIN missions` | Locally tested |
| **Agent Workforce** (`GET /workforce/*`, `PATCH /workforce/agents/{id}`) | `401` | `403` (ws route & shared agent `PATCH`) | `GET 200` / `PATCH 403` | `200` (needs agent `admin` for `PATCH`) | `401` | Shared agent mutation gated by `access_level='admin'` | Locally tested |
| **Trust Observatory** (`GET /trust/*`, `POST /receipts/{id}/verify`) | `401` | `403` (ws) / `404` guessed `receipt_id`/`mission_id` | `200` (`POST` requires CSRF) | `200` | `401` | Receipts scoped via `mission_task_links` | Locally tested |
| **Audit Log** (`GET /api/audit`, `GET /trust/audit`, `GET /api/events/poll`) | Public non-ws only | Excludes foreign ws `task.*`, `receipt.*`, `reputation.*`, `discovery.*`, `workspace.*`, `resource.*`, `governance.*` | Own ws + public | Own ws + public | Same as anon | `is_public_audit_record()` drops any `workspace_id`-tagged payload | Locally tested |
| **Outbox** (`GET /api/events/outbox`, `GET /api/events/stream`) | `401` if `?workspace_id=` | `403` if foreign `workspace_id` | Own ws | Own ws | `401` | `workspace_id IN (allowed_ws)` | Locally tested |
| **Governance** (`settings`, `policies`, `proposals`, `vote`, `finalize`, `security-summary`) | `401` | `403` | `GET 200` / mut `403` | `200` | `401` | Composite FK `(workspace_id, proposal_id)` + append-only triggers | Locally tested |
| **Network Directory** (`GET /api/network/civilizations`) | Public opt-in fields only | Public opt-in fields only | Public opt-in fields only | Public opt-in fields only | Public opt-in fields only | Strictly omits emails, balances, `workspace_id`, private missions, audits | Locally tested |
| **Inter-Civ Collaborations** (`collaborations`, `decide`) | `401` | `403` unsolicited (`target.allow_inter_civ=0`) / `403` self-accept | `GET 200` / mut `403` | Dual consent only | `401` | `CHECK (initiator != target)` | Locally tested |

### Live Two-Account Firebase Browser Isolation
- **Status:** `Blocked` (no live Firebase test credentials or connected visible browser session provided in this audit; server-side Firebase enforcement + dev-mode two-user isolation passed offline in `test_firebase_auth.py` and `test_release_audit_matrix.py`).
