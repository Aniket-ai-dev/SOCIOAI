# SocioAI — PostgreSQL & Neon Compatibility Verification

**Date:** 2026-12-28  
**Branch:** `feat/socioai-v2` (base commit `c8adc92`)  
**Driver Installed:** `psycopg 3.3.11` (`prepare_threshold=None` configured in [db.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/src/agentnet/db.py) for PgBouncer transaction-pooling safety).  
**Disposable PostgreSQL DSN Available:** **NO** (`DATABASE_URL` and `TEST_DATABASE_URL` unset in local environment; Neon `socioai-db` Production and `socioai-db-staging` NOT accessed in this audit).

---

## 1. Static SQL & Dual-Dialect Audit (Migrations `001`–`008`)

Automated static scan across [migrations.py](file:///c:/Projects/AIAGENTSOCIALMEDIA/src/agentnet/migrations.py) and all `src/agentnet/**/*.py` modules:

| Migration | Name | `INSERT OR IGNORE` in PG DDL | `AUTOINCREMENT` | `DATETIME()` | `PRAGMA` | `ROWID` | Status |
| :---: | --- | :---: | :---: | :---: | :---: | :---: | --- |
| `001` | `identity_workspaces_and_rep_seq` | NONE | NONE | NONE | NONE | NONE | Code inspected (previously live-verified on Neon staging) |
| `002` | `missions_stages_artifacts_idempotency` | NONE | NONE | NONE | NONE | NONE | Code inspected (previously live-verified on Neon staging) |
| `003` | `outbox_events` | NONE | NONE | NONE | NONE | NONE | Code inspected (previously live-verified on Neon staging) |
| `004` | `security_lab_runs` | NONE | NONE | NONE | NONE | NONE | Code inspected (previously live-verified on Neon staging) |
| `005` | `firebase_auth_and_account_lifecycle` | NONE | NONE | NONE | NONE | NONE | Code inspected (previously live-verified on Neon staging) |
| `006` | `civilization_economy_and_marketplace` | NONE | NONE | NONE | NONE | NONE | Code inspected (`python_fn` installs PL/pgSQL triggers intact without `;` splitting) |
| `007` | `workforce_dependencies_and_outbox_delivery` | NONE | NONE | NONE | NONE | NONE | Code inspected (`_column_exists` uses `information_schema.columns` on Postgres) |
| `008` | `governance_network_and_collab` | NONE | NONE | NONE | NONE | NONE | Code inspected (reuses `socioai_forbid_mutation()` from `006`) |

### Key Compatibility Findings
- **`%` inside PL/pgSQL trigger message:** `RAISE EXCEPTION 'Append-only record in % cannot be modified or deleted', TG_TABLE_NAME;` — `translate_sqlite_to_pg()` preserves the single `%` literal cleanly (`True`), and `conn.execute(sql)` passes `params=None` so `psycopg v3` performs zero client-side `%` interpolation.
- **No session-scoped locks:** Every advisory lock in the codebase uses transaction-scoped `pg_advisory_xact_lock(...)` (automatically released on `COMMIT`/`ROLLBACK` — safe on Neon PgBouncer transaction pooling!).
- **Row locking:** `ledger.py` uses `FOR UPDATE` on Postgres; `worker.py` uses `FOR UPDATE OF m SKIP LOCKED` on Postgres.
- **Prepared statements:** `PostgresConnection` initializes `psycopg.connect(dsn, autocommit=False, prepare_threshold=None)`.
- **Boolean/integer parity:** All flag columns (`emergency_stop`, `verified_flag`, `is_reversal`, `allow_inter_civ`, `require_owner_for_high_risk`, `emergency_recovery_checklist_required`, `email_verified`) use `INTEGER` across both dialects.

---

## 2. Advisory Lock Hierarchy (Deadlock-Free Acyclic Proof)

| Lock ID | Module | Purpose | May Acquire Next |
| :---: | --- | --- | --- |
| `741970` | (reserved) | Future workforce scheduler | `741960`–`741901` |
| `741960` | `governance/service.py` | Policy versions, votes, proposal tallies | `741901` |
| `741950` | `economy/marketplace.py` | Offer accept, settle, cancel, dispute resolve | `741940`, `741901` |
| `741940` | `economy/ledger.py` | Double-entry sequences, balances, idempotency | `741901` |
| `741930` | `reputation.py` | Beta updates, `event_seq`, peer reviews | `741901` |
| `741920` | `events/outbox.py` | Monotonic outbox `seq` (called after domain commit) | none |
| `741910` | `migrations.py` | Schema migration runner | none |
| `741901` | `audit.py` | SHA-256 hash-chain `seq` & `prev_hash` | none |

Strict descending order guarantees zero lock-inversion deadlocks.

---

## 3. Live PostgreSQL Verification Matrix

| Check | Result | Classification |
| --- | --- | --- |
| Migrations `001`–`005` on Neon `socioai-db-staging` | Previously passed (Phase 0–3 report) | Staging verified (prior run) |
| Clean initialization `001`–`008` on PostgreSQL | No disposable non-Production DSN available | **Blocked** |
| Upgrade migration `005 → 008` on PostgreSQL | Verified on SQLite (`OWNER_PRESERVED: own_old`); live PG pending | **Blocked** (PG) / Locally tested (SQLite) |
| Composite FKs & append-only PL/pgSQL triggers | Static SQL verified; live PG execution pending | **Blocked** |
| Immutable `marketplace_agreements` trigger (`IS DISTINCT FROM`) | Static SQL verified; live PG execution pending | **Blocked** |
| Concurrent transfers / escrow settlements / building upgrades on PG | Verified multi-threaded on SQLite (`2×200, 4×409`); live PG pending | **Blocked** |
| `FOR UPDATE OF m SKIP LOCKED` worker claim & lease recovery on PG | Static SQL verified; live PG execution pending | **Blocked** |
| PgBouncer transaction-pooling under `006`–`008` | `prepare_threshold=None` + `pg_advisory_xact_lock` confirmed in code | **Blocked** (live) |

**Required before Production Review:** Run migrations `006`–`008`, trigger tamper tests, and concurrent double-spend tests against `socioai-db-staging` (never `socioai-db`) once staging deploy is authorized.
