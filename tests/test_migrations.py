"""Tests for versioned dual-dialect migrations and Postgres-safe reputation ordering."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from agentnet.config import Settings
from agentnet.db import connect, init_db
from agentnet.identity import generate_keypair, pubkey_to_b64
from agentnet.migrations import MIGRATIONS, applied_versions, run_migrations
from agentnet.registry import approve_owner
from agentnet.reputation import (
    apply_receipt_to_reputation,
    get_reputation_history,
    issue_signed_receipt,
)


def test_migrations_apply_idempotently_and_preserve_data(tmp_path: Path) -> None:
    db_file = tmp_path / "mig.db"
    init_db(db_file)
    conn = connect(db_file)
    try:
        expected = {m.version for m in MIGRATIONS}
        assert applied_versions(conn) == expected
        # Second run is a clean no-op.
        assert run_migrations(conn) == []
        # All 14 legacy tables + SocioAI tables exist.
        tables = {
            str(r["name"])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for name in (
            "owners",
            "agents",
            "tasks",
            "task_receipts",
            "reputation_events",
            "audit_log",
            "users",
            "user_identities",
            "user_sessions",
            "workspaces",
            "workspace_members",
            "workspace_agent_access",
            "missions",
            "mission_stages",
            "mission_artifacts",
            "outbox_events",
            "security_lab_runs",
        ):
            assert name in tables
    finally:
        conn.close()


def test_reputation_history_uses_event_seq_without_rowid(tmp_path: Path) -> None:
    db_file = tmp_path / "rep_seq.db"
    init_db(db_file)
    conn = connect(db_file)
    settings = Settings(db_path=db_file)
    try:
        srv_priv, srv_pub = generate_keypair()
        _, o_pub = generate_keypair()
        _, a_pub = generate_keypair()
        approve_owner(
            conn,
            owner_id="org-seq",
            display_name="Org Seq",
            pubkey_b64=pubkey_to_b64(o_pub),
            approved_by="admin",
        )
        now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
        ts = now.isoformat()
        conn.execute(
            """
            INSERT INTO agents (
                agent_id, owner_id, name, name_skeleton, pubkey_b64,
                skills_json, permissions_json, endpoint_url, card_json,
                delegation_jws, status, max_concurrency, created_at, updated_at
            ) VALUES ('bot-seq', 'org-seq', 'BotSeq', 'botseq', ?, '[]', '[]',
                      'https://example.com', '{}', 'jws', 'active', 1, ?, ?)
            """,
            (pubkey_to_b64(a_pub), ts, ts),
        )
        conn.execute("INSERT INTO reputation_state VALUES ('bot-seq', 2.0, 2.0, ?, 0, 0)", (ts,))
        conn.execute(
            "INSERT INTO tasks (task_id, topic, kind, risk, status, created_at) "
            "VALUES ('t1', 'q1', 'direct', 'low', 'completed', ?), "
            "('t2', 'q2', 'direct', 'low', 'completed', ?)",
            (ts, ts),
        )
        conn.commit()

        r1 = issue_signed_receipt(
            conn,
            server_private_key=srv_priv,
            task_id="t1",
            agent_id="bot-seq",
            role="solver",
            owner_id="org-seq",
            partner_owner_id=None,
            outcome="pass",
            output_sha256="aaa",
            verifier_details={},
            now=now,
        )
        r2 = issue_signed_receipt(
            conn,
            server_private_key=srv_priv,
            task_id="t2",
            agent_id="bot-seq",
            role="solver",
            owner_id="org-seq",
            partner_owner_id=None,
            outcome="wrong_answer",
            output_sha256="bbb",
            verifier_details={},
            now=now,
        )
        apply_receipt_to_reputation(
            conn, receipt_id=r1["receipt_id"], server_pubkey=srv_pub, settings=settings, now=now
        )
        apply_receipt_to_reputation(
            conn, receipt_id=r2["receipt_id"], server_pubkey=srv_pub, settings=settings, now=now
        )
        history = get_reputation_history(conn, "bot-seq")
        assert len(history) == 2
        assert history[0]["delta_alpha"] == 1.0
        assert history[1]["delta_beta"] == 4.0
    finally:
        conn.close()
