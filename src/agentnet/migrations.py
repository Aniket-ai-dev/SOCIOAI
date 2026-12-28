"""Versioned dual-dialect (SQLite + Postgres) schema migration runner.

Preserves all 14 existing AgentNet tables untouched and upgrades databases
idempotently with tracked versions in `schema_migrations`.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from agentnet.db import is_postgres, utc_now_iso

_PG_MIGRATION_LOCK_ID = 741910


@dataclass(frozen=True)
class Migration:
    version: str
    name: str
    sql_sqlite: str = ""
    sql_postgres: str = ""
    python_fn: Callable[[Any], None] | None = None


def _ensure_migrations_table(conn: Any) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )


def _column_exists(conn: Any, table: str, column: str) -> bool:
    if is_postgres(conn):
        row = conn.execute(
            """
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = ?
              AND column_name = ?
            LIMIT 1
            """,
            (table, column),
        ).fetchone()
        return row is not None
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(str(r["name"]) == column for r in rows)


def _add_reputation_event_seq(conn: Any) -> None:
    """Add deterministic event_seq column to reputation_events so Postgres never uses rowid."""
    if not _column_exists(conn, "reputation_events", "event_seq"):
        col_type = "BIGINT" if is_postgres(conn) else "INTEGER"
        conn.execute(
            f"ALTER TABLE reputation_events ADD COLUMN event_seq {col_type} NOT NULL DEFAULT 0"
        )
    # Backfill existing rows deterministically if any have event_seq == 0.
    has_zero = conn.execute(
        "SELECT 1 FROM reputation_events WHERE event_seq = 0 LIMIT 1"
    ).fetchone()
    if has_zero:
        order_col = "event_id" if is_postgres(conn) else "rowid"
        rows = conn.execute(
            f"SELECT event_id FROM reputation_events ORDER BY created_at ASC, {order_col} ASC"
        ).fetchall()
        for idx, row in enumerate(rows, start=1):
            conn.execute(
                "UPDATE reputation_events SET event_seq = ? WHERE event_id = ?",
                (idx, str(row["event_id"])),
            )


MIGRATION_001_SQL = """
CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    identity_provider TEXT NOT NULL,
    provider_subject TEXT NOT NULL,
    email TEXT,
    display_name TEXT NOT NULL,
    avatar_id TEXT NOT NULL DEFAULT 'mayor_teal',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(identity_provider, provider_subject)
);

CREATE TABLE IF NOT EXISTS user_sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(user_id),
    token_hash TEXT NOT NULL UNIQUE,
    csrf_token TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workspaces (
    workspace_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    created_by TEXT NOT NULL REFERENCES users(user_id),
    theme_id TEXT NOT NULL DEFAULT 'starter_village',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused')),
    emergency_stop INTEGER NOT NULL DEFAULT 0,
    onboarding_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workspace_members (
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    user_id TEXT NOT NULL REFERENCES users(user_id),
    role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'operator', 'viewer')),
    created_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, user_id)
);

CREATE TABLE IF NOT EXISTS workspace_agent_access (
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
    access_level TEXT NOT NULL CHECK (access_level IN ('visible', 'usable', 'admin')),
    granted_by TEXT NOT NULL REFERENCES users(user_id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, agent_id)
);

CREATE TABLE IF NOT EXISTS user_preferences (
    user_id TEXT PRIMARY KEY REFERENCES users(user_id),
    reduced_motion INTEGER NOT NULL DEFAULT 0,
    low_performance INTEGER NOT NULL DEFAULT 0,
    sound_enabled INTEGER NOT NULL DEFAULT 0,
    onboarding_step TEXT NOT NULL DEFAULT 'welcome',
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_user_sessions_user ON user_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_workspace_members_user ON workspace_members(user_id);
CREATE INDEX IF NOT EXISTS idx_ws_agent_access_agent ON workspace_agent_access(agent_id);
"""

MIGRATION_002_SQL = """
CREATE TABLE IF NOT EXISTS missions (
    mission_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    created_by TEXT NOT NULL REFERENCES users(user_id),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    task_type TEXT NOT NULL,
    risk_level TEXT NOT NULL CHECK (risk_level IN ('low', 'high')),
    status TEXT NOT NULL CHECK (
        status IN (
            'draft', 'planning', 'awaiting_approval', 'queued', 'running',
            'verifying', 'completed', 'partially_verified', 'failed',
            'cancel_requested', 'cancelled', 'human_review_required', 'unable_to_verify'
        )
    ),
    execution_mode TEXT NOT NULL DEFAULT 'standard',
    verification_profile TEXT NOT NULL,
    plan_json TEXT,
    result_json TEXT,
    error_text TEXT,
    idempotency_key TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_missions_ws_idem
ON missions(workspace_id, idempotency_key)
WHERE idempotency_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_missions_workspace
ON missions(workspace_id, created_at);

CREATE TABLE IF NOT EXISTS mission_task_links (
    mission_id TEXT NOT NULL REFERENCES missions(mission_id),
    task_id TEXT NOT NULL REFERENCES tasks(task_id),
    stage_role TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (mission_id, task_id)
);

CREATE TABLE IF NOT EXISTS mission_stages (
    stage_id TEXT PRIMARY KEY,
    mission_id TEXT NOT NULL REFERENCES missions(mission_id),
    stage_order INTEGER NOT NULL,
    stage_name TEXT NOT NULL,
    stage_status TEXT NOT NULL CHECK (
        stage_status IN (
            'pending', 'running', 'completed', 'failed', 'cancelled',
            'skipped', 'human_review_required', 'unable_to_verify'
        )
    ),
    agent_id TEXT REFERENCES agents(agent_id),
    input_summary TEXT,
    output_summary TEXT,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_mission_stages_mission
ON mission_stages(mission_id, stage_order);

CREATE TABLE IF NOT EXISTS mission_approvals (
    approval_id TEXT PRIMARY KEY,
    mission_id TEXT NOT NULL REFERENCES missions(mission_id),
    decided_by TEXT NOT NULL REFERENCES users(user_id),
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    note TEXT NOT NULL DEFAULT '',
    policy_snapshot_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mission_artifacts (
    artifact_id TEXT PRIMARY KEY,
    mission_id TEXT NOT NULL REFERENCES missions(mission_id),
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    artifact_type TEXT NOT NULL,
    title TEXT NOT NULL,
    storage_backend TEXT NOT NULL DEFAULT 'inline_db',
    storage_key TEXT NOT NULL,
    inline_content TEXT,
    content_hash TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mission_artifacts_ws
ON mission_artifacts(workspace_id, mission_id);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    workspace_id TEXT NOT NULL,
    idem_key TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    response_json TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, idem_key, endpoint)
);
"""

MIGRATION_003_OUTBOX_SQLITE = """
CREATE TABLE IF NOT EXISTS outbox_events (
    seq INTEGER PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    workspace_id TEXT,
    mission_id TEXT,
    actor_id TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_outbox_workspace_seq ON outbox_events(workspace_id, seq);
"""

MIGRATION_003_OUTBOX_PG = """
CREATE TABLE IF NOT EXISTS outbox_events (
    seq BIGINT PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    workspace_id TEXT,
    mission_id TEXT,
    actor_id TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_outbox_workspace_seq ON outbox_events(workspace_id, seq);
"""

MIGRATION_004_SECURITY_LAB_SQL = """
CREATE TABLE IF NOT EXISTS security_lab_runs (
    run_id TEXT PRIMARY KEY,
    workspace_id TEXT,
    requested_by TEXT NOT NULL,
    scenario TEXT NOT NULL CHECK (scenario IN ('impersonation', 'fake_reviews', 'bad_work')),
    environment_label TEXT NOT NULL DEFAULT 'ISOLATED_SANDBOX',
    overall_verdict TEXT NOT NULL CHECK (
        overall_verdict IN ('BLOCKED', 'PARTIAL', 'SUCCESS', 'ERROR')
    ),
    results_json TEXT NOT NULL,
    raw_report TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_security_lab_runs_ws ON security_lab_runs(workspace_id, created_at);
"""


def _add_firebase_user_columns(conn: Any) -> None:
    """Add lifecycle columns to users idempotently for SQLite and Postgres."""
    if not _column_exists(conn, "users", "email_verified"):
        conn.execute("ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0")
    if not _column_exists(conn, "users", "disabled_at"):
        conn.execute("ALTER TABLE users ADD COLUMN disabled_at TEXT")
    if not _column_exists(conn, "users", "last_login_at"):
        conn.execute("ALTER TABLE users ADD COLUMN last_login_at TEXT")


MIGRATION_005_FIREBASE_SQL = """
CREATE TABLE IF NOT EXISTS user_identities (
    provider TEXT NOT NULL,
    provider_subject TEXT NOT NULL,
    user_id TEXT NOT NULL REFERENCES users(user_id),
    sign_in_method TEXT NOT NULL,
    email_verified INTEGER NOT NULL DEFAULT 0,
    linked_at TEXT NOT NULL,
    PRIMARY KEY (provider, provider_subject, sign_in_method)
);
CREATE INDEX IF NOT EXISTS idx_user_identities_user ON user_identities(user_id);
"""

MIGRATION_006_SQL_COMMON = """
CREATE TABLE IF NOT EXISTS civilizations (
    civilization_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL UNIQUE REFERENCES workspaces(workspace_id),
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    motto TEXT NOT NULL DEFAULT '',
    owner_user_id TEXT NOT NULL REFERENCES users(user_id),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('forming', 'active', 'paused', 'archived')),
    visibility TEXT NOT NULL DEFAULT 'private'
        CHECK (visibility IN ('private', 'unlisted', 'public_directory')),
    banner_theme TEXT NOT NULL DEFAULT 'linen_teal',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS civilization_member_profiles (
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    user_id TEXT NOT NULL REFERENCES users(user_id),
    civic_title TEXT NOT NULL DEFAULT 'Citizen',
    joined_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, user_id),
    FOREIGN KEY (workspace_id, user_id) REFERENCES workspace_members(workspace_id, user_id)
);

CREATE TABLE IF NOT EXISTS civilization_buildings (
    building_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    building_key TEXT NOT NULL,
    owner_user_id TEXT NOT NULL REFERENCES users(user_id),
    label TEXT NOT NULL DEFAULT '',
    tx INTEGER NOT NULL CHECK (tx >= 0 AND tx < 48),
    ty INTEGER NOT NULL CHECK (ty >= 0 AND ty < 36),
    foot_w INTEGER NOT NULL CHECK (foot_w >= 1 AND foot_w <= 12),
    foot_h INTEGER NOT NULL CHECK (foot_h >= 1 AND foot_h <= 12),
    level INTEGER NOT NULL DEFAULT 1 CHECK (level >= 1 AND level <= 10),
    construction_state TEXT NOT NULL DEFAULT 'operational'
        CHECK (construction_state IN ('operational', 'upgrading', 'paused', 'locked')),
    cosmetic_skin TEXT NOT NULL DEFAULT 'default',
    capacity_agents INTEGER NOT NULL DEFAULT 2
        CHECK (capacity_agents >= 0 AND capacity_agents <= 20),
    required_resources_json TEXT NOT NULL DEFAULT '{}',
    visual_state_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    UNIQUE (workspace_id, building_key),
    UNIQUE (workspace_id, building_id)
);

CREATE TABLE IF NOT EXISTS building_upgrade_history (
    upgrade_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    building_id TEXT NOT NULL,
    from_level INTEGER NOT NULL,
    to_level INTEGER NOT NULL,
    cost_ledger_tx_id TEXT,
    requested_by TEXT NOT NULL REFERENCES users(user_id),
    status TEXT NOT NULL CHECK (status IN ('completed', 'cancelled', 'failed')),
    idempotency_key TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (workspace_id, building_id)
        REFERENCES civilization_buildings(workspace_id, building_id),
    UNIQUE (workspace_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS civilization_agent_assignments (
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
    building_id TEXT NOT NULL,
    slot_index INTEGER NOT NULL DEFAULT 0 CHECK (slot_index >= 0),
    assigned_by TEXT NOT NULL REFERENCES users(user_id),
    assigned_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, agent_id),
    FOREIGN KEY (workspace_id, building_id)
        REFERENCES civilization_buildings(workspace_id, building_id)
);

CREATE TABLE IF NOT EXISTS resource_accounts (
    account_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    account_kind TEXT NOT NULL CHECK (
        account_kind IN ('treasury', 'building', 'mission_escrow', 'external_source', 'sink')
    ),
    owner_ref TEXT NOT NULL,
    resource_type TEXT NOT NULL CHECK (
        resource_type IN ('compute_units', 'materials', 'research_credits', 'energy_units')
    ),
    balance_units BIGINT NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    CHECK (account_kind = 'external_source' OR balance_units >= 0),
    UNIQUE (workspace_id, account_id),
    UNIQUE (workspace_id, account_kind, owner_ref, resource_type)
);

CREATE TABLE IF NOT EXISTS resource_ledger_entries (
    entry_id TEXT PRIMARY KEY,
    seq BIGINT NOT NULL UNIQUE,
    tx_id TEXT NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    account_id TEXT NOT NULL,
    resource_type TEXT NOT NULL CHECK (
        resource_type IN ('compute_units', 'materials', 'research_credits', 'energy_units')
    ),
    delta_units BIGINT NOT NULL,
    entry_kind TEXT NOT NULL CHECK (
        entry_kind IN (
            'allocation', 'contribution', 'transfer', 'reserve',
            'consume', 'refund', 'escrow_lock', 'escrow_release', 'reconcile'
        )
    ),
    reason TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    idempotency_key TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (workspace_id, account_id)
        REFERENCES resource_accounts(workspace_id, account_id)
);
CREATE INDEX IF NOT EXISTS idx_ledger_ws_seq ON resource_ledger_entries(workspace_id, seq);
CREATE INDEX IF NOT EXISTS idx_ledger_tx ON resource_ledger_entries(tx_id);

CREATE TABLE IF NOT EXISTS ledger_idempotency (
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    idempotency_key TEXT NOT NULL,
    operation TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    tx_id TEXT,
    response_json TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (workspace_id, idempotency_key, operation)
);

CREATE TABLE IF NOT EXISTS contribution_events (
    contrib_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    actor_type TEXT NOT NULL CHECK (actor_type IN ('human', 'agent')),
    actor_id TEXT NOT NULL,
    category TEXT NOT NULL CHECK (
        category IN (
            'mission_completed', 'deliverable_verified', 'resource_contributed',
            'building_developed', 'review_submitted', 'governance_participation'
        )
    ),
    units BIGINT NOT NULL CHECK (units != 0),
    is_reversal INTEGER NOT NULL DEFAULT 0 CHECK (is_reversal IN (0, 1)),
    reversal_of_contrib_id TEXT,
    evidence_ref TEXT NOT NULL,
    verified_flag INTEGER NOT NULL DEFAULT 0 CHECK (verified_flag IN (0, 1)),
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (workspace_id, actor_type, actor_id, category, evidence_ref, is_reversal)
);
CREATE INDEX IF NOT EXISTS idx_contrib_ws_created ON contribution_events(workspace_id, created_at);

CREATE TABLE IF NOT EXISTS cosmetic_progression (
    workspace_id TEXT PRIMARY KEY REFERENCES workspaces(workspace_id),
    cosmetic_xp BIGINT NOT NULL DEFAULT 0 CHECK (cosmetic_xp >= 0),
    town_tier INTEGER NOT NULL DEFAULT 1 CHECK (town_tier >= 1 AND town_tier <= 20),
    unlocked_skins_json TEXT NOT NULL DEFAULT '["default"]',
    badges_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS marketplace_listings (
    listing_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    capability_tags_json TEXT NOT NULL DEFAULT '[]',
    resource_type TEXT NOT NULL CHECK (
        resource_type IN ('compute_units', 'materials', 'research_credits', 'energy_units')
    ),
    price_units BIGINT NOT NULL DEFAULT 0 CHECK (price_units >= 0),
    visibility TEXT NOT NULL DEFAULT 'workspace'
        CHECK (visibility IN ('workspace', 'network_public')),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('draft', 'active', 'paused', 'retired')),
    created_by TEXT NOT NULL REFERENCES users(user_id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (workspace_id, listing_id)
);

CREATE TABLE IF NOT EXISTS marketplace_offers (
    offer_id TEXT PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES marketplace_listings(listing_id),
    provider_workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    requester_workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    requester_user_id TEXT NOT NULL REFERENCES users(user_id),
    scope_summary TEXT NOT NULL,
    offered_resource_type TEXT NOT NULL CHECK (
        offered_resource_type IN ('compute_units', 'materials', 'research_credits', 'energy_units')
    ),
    offered_units BIGINT NOT NULL DEFAULT 0 CHECK (offered_units >= 0),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'accepted', 'rejected', 'withdrawn')),
    idempotency_key TEXT,
    request_hash TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (requester_workspace_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS marketplace_agreements (
    agreement_id TEXT PRIMARY KEY,
    offer_id TEXT NOT NULL UNIQUE REFERENCES marketplace_offers(offer_id),
    listing_id TEXT NOT NULL REFERENCES marketplace_listings(listing_id),
    provider_workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    requester_workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
    resource_type TEXT NOT NULL CHECK (
        resource_type IN ('compute_units', 'materials', 'research_credits', 'energy_units')
    ),
    amount_units BIGINT NOT NULL CHECK (amount_units >= 0),
    terms_json TEXT NOT NULL,
    terms_hash TEXT NOT NULL,
    escrow_tx_id TEXT,
    linked_mission_id TEXT REFERENCES missions(mission_id),
    completion_receipt_id TEXT REFERENCES task_receipts(receipt_id),
    status TEXT NOT NULL CHECK (
        status IN (
            'active', 'delivered', 'verified', 'disputed',
            'settled', 'refunded', 'cancelled'
        )
    ),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS marketplace_agreement_amendments (
    amendment_id TEXT PRIMARY KEY,
    agreement_id TEXT NOT NULL REFERENCES marketplace_agreements(agreement_id),
    proposed_by_workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    proposed_by_user_id TEXT NOT NULL REFERENCES users(user_id),
    summary TEXT NOT NULL,
    changes_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'accepted', 'rejected')),
    decided_by_user_id TEXT REFERENCES users(user_id),
    decided_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS marketplace_disputes (
    dispute_id TEXT PRIMARY KEY,
    agreement_id TEXT NOT NULL REFERENCES marketplace_agreements(agreement_id),
    opened_by_workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    opened_by_user_id TEXT NOT NULL REFERENCES users(user_id),
    authority_scope TEXT NOT NULL CHECK (authority_scope IN ('workspace', 'platform_moderation')),
    reason TEXT NOT NULL,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    resolution TEXT CHECK (
        resolution IN ('upheld_provider', 'refund_requester', 'split', 'dismissed')
    ),
    resolved_by TEXT,
    resolution_note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('open', 'escalated', 'under_review', 'resolved')),
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS marketplace_receipts (
    mkt_receipt_id TEXT PRIMARY KEY,
    agreement_id TEXT NOT NULL REFERENCES marketplace_agreements(agreement_id),
    mission_id TEXT REFERENCES missions(mission_id),
    task_receipt_id TEXT REFERENCES task_receipts(receipt_id),
    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
    provider_workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    requester_workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    amount_units BIGINT NOT NULL CHECK (amount_units >= 0),
    resource_type TEXT NOT NULL,
    ledger_tx_id TEXT,
    receipt_hash TEXT NOT NULL,
    settlement_kind TEXT NOT NULL CHECK (settlement_kind IN ('settled', 'refunded', 'split')),
    created_at TEXT NOT NULL
);
"""

MIGRATION_007_SQL_COMMON = """
CREATE TABLE IF NOT EXISTS agent_workforce_profiles (
    agent_id TEXT PRIMARY KEY REFERENCES agents(agent_id),
    availability TEXT NOT NULL DEFAULT 'available'
        CHECK (availability IN ('available', 'busy', 'offline', 'maintenance')),
    max_concurrent_missions INTEGER NOT NULL DEFAULT 2
        CHECK (max_concurrent_missions >= 1 AND max_concurrent_missions <= 20),
    capabilities_json TEXT NOT NULL DEFAULT '[]',
    cost_profile_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mission_assignments (
    assignment_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    mission_id TEXT NOT NULL REFERENCES missions(mission_id),
    stage_name TEXT NOT NULL,
    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
    role TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'assigned'
        CHECK (status IN ('assigned', 'running', 'completed', 'failed', 'released')),
    assigned_by TEXT NOT NULL,
    assigned_at TEXT NOT NULL,
    released_at TEXT,
    UNIQUE (mission_id, stage_name, agent_id)
);
CREATE INDEX IF NOT EXISTS idx_mission_assign_ws
    ON mission_assignments(workspace_id, agent_id, status);

CREATE TABLE IF NOT EXISTS mission_stage_dependencies (
    mission_id TEXT NOT NULL REFERENCES missions(mission_id),
    stage_name TEXT NOT NULL,
    depends_on_stage TEXT NOT NULL,
    PRIMARY KEY (mission_id, stage_name, depends_on_stage),
    CHECK (stage_name != depends_on_stage)
);

CREATE TABLE IF NOT EXISTS outbox_deliveries (
    delivery_id TEXT PRIMARY KEY,
    outbox_seq BIGINT NOT NULL,
    consumer_name TEXT NOT NULL,
    workspace_id TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'delivered', 'retry', 'dead_letter')),
    attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_at TEXT,
    last_error TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (outbox_seq, consumer_name)
);
CREATE INDEX IF NOT EXISTS idx_outbox_deliv_status ON outbox_deliveries(status, next_retry_at);
"""

MIGRATION_008_SQL_COMMON = """
CREATE TABLE IF NOT EXISTS governance_settings (
    workspace_id TEXT PRIMARY KEY REFERENCES workspaces(workspace_id),
    quorum_count INTEGER NOT NULL DEFAULT 1 CHECK (quorum_count >= 1 AND quorum_count <= 100),
    approval_threshold_pct INTEGER NOT NULL DEFAULT 51
        CHECK (approval_threshold_pct >= 1 AND approval_threshold_pct <= 100),
    allow_inter_civ INTEGER NOT NULL DEFAULT 0 CHECK (allow_inter_civ IN (0, 1)),
    max_auto_spend_units BIGINT NOT NULL DEFAULT 0 CHECK (max_auto_spend_units >= 0),
    require_owner_for_high_risk INTEGER NOT NULL DEFAULT 1
        CHECK (require_owner_for_high_risk IN (0, 1)),
    emergency_recovery_checklist_required INTEGER NOT NULL DEFAULT 1
        CHECK (emergency_recovery_checklist_required IN (0, 1)),
    updated_by TEXT NOT NULL REFERENCES users(user_id),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS governance_policies (
    policy_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    policy_key TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    rules_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'superseded', 'disabled')),
    created_by TEXT NOT NULL REFERENCES users(user_id),
    created_at TEXT NOT NULL,
    UNIQUE (workspace_id, policy_key, version)
);
CREATE INDEX IF NOT EXISTS idx_gov_policies_ws
    ON governance_policies(workspace_id, policy_key, status);

CREATE TABLE IF NOT EXISTS governance_proposals (
    proposal_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    proposer_user_id TEXT NOT NULL REFERENCES users(user_id),
    proposal_type TEXT NOT NULL CHECK (
        proposal_type IN (
            'policy_change', 'settings_change', 'agent_conduct',
            'dispute_escalation', 'collab_policy', 'recovery_plan'
        )
    ),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'passed', 'rejected', 'executed', 'cancelled')),
    quorum_required INTEGER NOT NULL DEFAULT 1,
    threshold_pct INTEGER NOT NULL DEFAULT 51,
    expires_at TEXT,
    decided_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (workspace_id, proposal_id)
);

CREATE TABLE IF NOT EXISTS governance_votes (
    vote_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    proposal_id TEXT NOT NULL,
    voter_user_id TEXT NOT NULL REFERENCES users(user_id),
    choice TEXT NOT NULL CHECK (choice IN ('yes', 'no', 'abstain')),
    rationale TEXT NOT NULL DEFAULT '',
    weight INTEGER NOT NULL DEFAULT 1 CHECK (weight >= 1),
    created_at TEXT NOT NULL,
    UNIQUE (proposal_id, voter_user_id),
    FOREIGN KEY (workspace_id, proposal_id)
        REFERENCES governance_proposals(workspace_id, proposal_id)
);

CREATE TABLE IF NOT EXISTS governance_decisions (
    decision_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    proposal_id TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('passed', 'rejected', 'executed', 'cancelled')),
    tally_json TEXT NOT NULL,
    executed_by TEXT NOT NULL REFERENCES users(user_id),
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (workspace_id, proposal_id)
        REFERENCES governance_proposals(workspace_id, proposal_id)
);

CREATE TABLE IF NOT EXISTS inter_civ_collaborations (
    collab_id TEXT PRIMARY KEY,
    initiator_workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    target_workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    scope_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'proposed'
        CHECK (status IN ('proposed', 'active', 'rejected', 'revoked')),
    proposed_by TEXT NOT NULL REFERENCES users(user_id),
    accepted_by TEXT REFERENCES users(user_id),
    revoked_by TEXT REFERENCES users(user_id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (initiator_workspace_id != target_workspace_id)
);

CREATE TABLE IF NOT EXISTS emergency_recovery_events (
    event_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    action TEXT NOT NULL CHECK (action IN ('stop', 'recovery_requested', 'resumed')),
    actor_user_id TEXT NOT NULL REFERENCES users(user_id),
    checklist_json TEXT NOT NULL DEFAULT '{}',
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_emerg_rec_ws ON emergency_recovery_events(workspace_id, created_at);
"""


def _install_phase5_triggers(conn: Any) -> None:
    """Install append-only & immutability triggers safely on both SQLite and Postgres."""
    if is_postgres(conn):
        conn.execute(
            """
            CREATE OR REPLACE FUNCTION socioai_forbid_mutation() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION
                    'Append-only record in % cannot be modified or deleted',
                    TG_TABLE_NAME;
            END;
            $$ LANGUAGE plpgsql
            """
        )
        conn.execute(
            """
            CREATE OR REPLACE FUNCTION socioai_forbid_agreement_term_change() RETURNS trigger AS $$
            BEGIN
                IF OLD.terms_hash IS DISTINCT FROM NEW.terms_hash
                   OR OLD.terms_json IS DISTINCT FROM NEW.terms_json
                   OR OLD.provider_workspace_id IS DISTINCT FROM NEW.provider_workspace_id
                   OR OLD.requester_workspace_id IS DISTINCT FROM NEW.requester_workspace_id
                   OR OLD.agent_id IS DISTINCT FROM NEW.agent_id
                   OR OLD.offer_id IS DISTINCT FROM NEW.offer_id
                   OR OLD.listing_id IS DISTINCT FROM NEW.listing_id
                   OR OLD.amount_units IS DISTINCT FROM NEW.amount_units
                   OR OLD.resource_type IS DISTINCT FROM NEW.resource_type THEN
                    RAISE EXCEPTION 'Marketplace agreement terms are immutable after acceptance';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql
            """
        )
        for tbl in ("resource_ledger_entries", "contribution_events", "marketplace_receipts"):
            conn.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl}")
            conn.execute(
                f"CREATE TRIGGER trg_{tbl}_append_only "
                f"BEFORE UPDATE OR DELETE ON {tbl} "
                f"FOR EACH ROW EXECUTE FUNCTION socioai_forbid_mutation()"
            )
        conn.execute(
            "DROP TRIGGER IF EXISTS trg_marketplace_agreements_immutable ON marketplace_agreements"
        )
        conn.execute(
            "CREATE TRIGGER trg_marketplace_agreements_immutable "
            "BEFORE UPDATE ON marketplace_agreements "
            "FOR EACH ROW EXECUTE FUNCTION socioai_forbid_agreement_term_change()"
        )
        return

    for tbl in ("resource_ledger_entries", "contribution_events", "marketplace_receipts"):
        conn.execute(
            f"""
            CREATE TRIGGER IF NOT EXISTS trg_{tbl}_no_update
            BEFORE UPDATE ON {tbl}
            BEGIN
                SELECT RAISE(ABORT, 'Append-only table {tbl} cannot be updated');
            END
            """
        )
        conn.execute(
            f"""
            CREATE TRIGGER IF NOT EXISTS trg_{tbl}_no_delete
            BEFORE DELETE ON {tbl}
            BEGIN
                SELECT RAISE(ABORT, 'Append-only table {tbl} cannot be deleted');
            END
            """
        )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_marketplace_agreements_immutable
        BEFORE UPDATE ON marketplace_agreements
        WHEN OLD.terms_hash != NEW.terms_hash
          OR OLD.terms_json != NEW.terms_json
          OR OLD.provider_workspace_id != NEW.provider_workspace_id
          OR OLD.requester_workspace_id != NEW.requester_workspace_id
          OR OLD.agent_id != NEW.agent_id
          OR OLD.offer_id != NEW.offer_id
          OR OLD.listing_id != NEW.listing_id
          OR OLD.amount_units != NEW.amount_units
          OR OLD.resource_type != NEW.resource_type
        BEGIN
            SELECT RAISE(ABORT, 'Marketplace agreement terms are immutable after acceptance');
        END
        """
    )


def _add_phase6_mission_columns(conn: Any) -> None:
    """Add lease, retry, timeout, and provider_mode columns to missions & stages idempotently."""
    mission_cols = (
        ("claimed_by", "TEXT"),
        ("lease_expires_at", "TEXT"),
        ("retry_count", "INTEGER NOT NULL DEFAULT 0"),
        ("max_retries", "INTEGER NOT NULL DEFAULT 2"),
        ("timeout_seconds", "INTEGER NOT NULL DEFAULT 120"),
        ("provider_mode", "TEXT NOT NULL DEFAULT 'standard'"),
    )
    for col, spec in mission_cols:
        if not _column_exists(conn, "missions", col):
            conn.execute(f"ALTER TABLE missions ADD COLUMN {col} {spec}")

    stage_cols = (
        ("retry_count", "INTEGER NOT NULL DEFAULT 0"),
        ("timeout_seconds", "INTEGER NOT NULL DEFAULT 60"),
        ("depends_on_json", "TEXT NOT NULL DEFAULT '[]'"),
    )
    for col, spec in stage_cols:
        if not _column_exists(conn, "mission_stages", col):
            conn.execute(f"ALTER TABLE mission_stages ADD COLUMN {col} {spec}")


def _install_phase7_triggers(conn: Any) -> None:
    """Protect governance votes & decisions as strictly append-only."""
    if is_postgres(conn):
        for tbl in ("governance_votes", "governance_decisions"):
            conn.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl}")
            conn.execute(
                f"CREATE TRIGGER trg_{tbl}_append_only "
                f"BEFORE UPDATE OR DELETE ON {tbl} "
                f"FOR EACH ROW EXECUTE FUNCTION socioai_forbid_mutation()"
            )
        return
    for tbl in ("governance_votes", "governance_decisions"):
        conn.execute(
            f"""
            CREATE TRIGGER IF NOT EXISTS trg_{tbl}_no_update
            BEFORE UPDATE ON {tbl}
            BEGIN
                SELECT RAISE(ABORT, 'Append-only table {tbl} cannot be updated');
            END
            """
        )
        conn.execute(
            f"""
            CREATE TRIGGER IF NOT EXISTS trg_{tbl}_no_delete
            BEFORE DELETE ON {tbl}
            BEGIN
                SELECT RAISE(ABORT, 'Append-only table {tbl} cannot be deleted');
            END
            """
        )


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version="001",
        name="identity_workspaces_and_rep_seq",
        sql_sqlite=MIGRATION_001_SQL,
        sql_postgres=MIGRATION_001_SQL,
        python_fn=_add_reputation_event_seq,
    ),
    Migration(
        version="002",
        name="missions_stages_artifacts_idempotency",
        sql_sqlite=MIGRATION_002_SQL,
        sql_postgres=MIGRATION_002_SQL,
    ),
    Migration(
        version="003",
        name="outbox_events",
        sql_sqlite=MIGRATION_003_OUTBOX_SQLITE,
        sql_postgres=MIGRATION_003_OUTBOX_PG,
    ),
    Migration(
        version="004",
        name="security_lab_runs",
        sql_sqlite=MIGRATION_004_SECURITY_LAB_SQL,
        sql_postgres=MIGRATION_004_SECURITY_LAB_SQL,
    ),
    Migration(
        version="005",
        name="firebase_auth_and_account_lifecycle",
        sql_sqlite=MIGRATION_005_FIREBASE_SQL,
        sql_postgres=MIGRATION_005_FIREBASE_SQL,
        python_fn=_add_firebase_user_columns,
    ),
    Migration(
        version="006",
        name="civilization_economy_and_marketplace",
        sql_sqlite=MIGRATION_006_SQL_COMMON,
        sql_postgres=MIGRATION_006_SQL_COMMON,
        python_fn=_install_phase5_triggers,
    ),
    Migration(
        version="007",
        name="workforce_dependencies_and_outbox_delivery",
        sql_sqlite=MIGRATION_007_SQL_COMMON,
        sql_postgres=MIGRATION_007_SQL_COMMON,
        python_fn=_add_phase6_mission_columns,
    ),
    Migration(
        version="008",
        name="governance_network_and_collab",
        sql_sqlite=MIGRATION_008_SQL_COMMON,
        sql_postgres=MIGRATION_008_SQL_COMMON,
        python_fn=_install_phase7_triggers,
    ),
)


def applied_versions(conn: Any) -> set[str]:
    _ensure_migrations_table(conn)
    rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
    return {str(r["version"]) for r in rows}


def _exec_script_transactional(conn: Any, script: str) -> None:
    """Execute DDL statements individually without SQLite executescript() implicit commit."""
    for stmt in script.split(";"):
        clean = stmt.strip()
        if clean:
            conn.execute(clean)


def run_migrations(conn: Any) -> list[str]:
    """Apply any pending versioned migrations atomically; return newly applied versions.

    On Postgres, runs all pending migrations inside a single transaction guarded by
    `pg_advisory_xact_lock`, which is 100% safe on Neon PgBouncer transaction pooling
    (session-scoped `pg_advisory_lock` can leak across pooled connections on commit).
    """
    pg = is_postgres(conn)
    if pg:
        conn.execute("SELECT pg_advisory_xact_lock(?)", (_PG_MIGRATION_LOCK_ID,))
        _ensure_migrations_table(conn)
        done = applied_versions(conn)
        newly_applied: list[str] = []
        try:
            for mig in MIGRATIONS:
                if mig.version in done:
                    continue
                if mig.sql_postgres.strip():
                    _exec_script_transactional(conn, mig.sql_postgres)
                if mig.python_fn is not None:
                    mig.python_fn(conn)
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                    (mig.version, mig.name, utc_now_iso()),
                )
                newly_applied.append(mig.version)
            conn.commit()
            return newly_applied
        except Exception:
            conn.rollback()
            raise

    _ensure_migrations_table(conn)
    conn.commit()
    done = applied_versions(conn)
    newly_applied_sqlite: list[str] = []
    for mig in MIGRATIONS:
        if mig.version in done:
            continue
        try:
            if mig.sql_sqlite.strip():
                _exec_script_transactional(conn, mig.sql_sqlite)
            if mig.python_fn is not None:
                mig.python_fn(conn)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (mig.version, mig.name, utc_now_iso()),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        newly_applied_sqlite.append(mig.version)
    return newly_applied_sqlite


def main(argv: list[str] | None = None) -> int:
    import os

    from agentnet.config import get_settings
    from agentnet.db import connect

    parser = argparse.ArgumentParser(
        prog="agentnet.migrations", description="SocioAI versioned DB migration tool"
    )
    parser.add_argument("action", choices=("status", "upgrade"))
    args = parser.parse_args(argv)

    cfg = get_settings()
    # Prefer direct/unpooled Postgres URL when running migration CLI.
    unpooled = os.getenv("DATABASE_URL_UNPOOLED", "").strip()
    target_dsn = unpooled or cfg.database_url
    conn = connect(cfg.db_path, database_url=target_dsn)
    try:
        if args.action == "status":
            done = applied_versions(conn)
            for mig in MIGRATIONS:
                mark = "APPLIED" if mig.version in done else "PENDING"
                print(f"{mig.version} {mig.name}: {mark}")
            return 0
        applied = run_migrations(conn)
        if applied:
            print(f"Applied migrations: {', '.join(applied)}")
        else:
            print("Schema already up to date.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
