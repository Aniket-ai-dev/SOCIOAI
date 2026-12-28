"""Unit tests for receipt-backed reputation, asymmetric penalty, decay, and Sybil damping."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from a2a.types import AgentCard, AgentInterface, AgentProvider, AgentSkill

from agentnet.config import Settings
from agentnet.db import connect, init_db
from agentnet.identity import (
    card_to_dict,
    generate_keypair,
    issue_delegation,
    pubkey_to_b64,
    sign_agent_card,
    sign_challenge,
)
from agentnet.registry import approve_owner, issue_challenge, register_agent
from agentnet.reputation import (
    ReputationError,
    apply_decay,
    apply_receipt_to_reputation,
    issue_signed_receipt,
    submit_peer_review,
)


def _seed_agents(tmp_path: Path):
    db_file = tmp_path / "rep.db"
    init_db(db_file)
    conn = connect(db_file)
    settings = Settings(db_path=db_file)
    srv_priv, srv_pub = generate_keypair()
    o1_priv, o1_pub = generate_keypair()
    o2_priv, o2_pub = generate_keypair()
    approve_owner(
        conn,
        owner_id="owner-1",
        display_name="O1",
        pubkey_b64=pubkey_to_b64(o1_pub),
        approved_by="a",
    )
    approve_owner(
        conn,
        owner_id="owner-2",
        display_name="O2",
        pubkey_b64=pubkey_to_b64(o2_pub),
        approved_by="a",
    )
    specs = [
        ("owner-1", o1_priv, "agent-oak", "Agent-Oak"),
        ("owner-1", o1_priv, "agent-sybil", "Agent-Sybil"),
        ("owner-2", o2_priv, "agent-pine", "Agent-Pine"),
    ]
    for owner_id, o_priv, aid, name in specs:
        a_priv, a_pub = generate_keypair()
        pb = pubkey_to_b64(a_pub)
        url = f"http://127.0.0.1:8000/agents/{aid}/a2a"
        ch = issue_challenge(conn, subject_id=aid)
        sig = sign_challenge(a_priv, ch["nonce"], aid, "register", ch["expires_at"])
        deleg = issue_delegation(
            o_priv,
            owner_id=owner_id,
            agent_id=aid,
            agent_name=name,
            agent_pubkey_b64=pb,
            skills=["math_solving"],
            permissions=["task:solve"],
        )
        card = sign_agent_card(
            AgentCard(
                name=name,
                description="Solves math.",
                supported_interfaces=[
                    AgentInterface(url=url, protocol_binding="HTTP+JSON", protocol_version="1.0")
                ],
                provider=AgentProvider(organization=owner_id),
                version="1.0.0",
                skills=[AgentSkill(id="math_solving", name="Solve", description="Solve")],
            ),
            a_priv,
            kid=aid,
        )
        register_agent(
            conn,
            agent_id=aid,
            owner_id=owner_id,
            name=name,
            pubkey_b64=pb,
            skills=["math_solving"],
            permissions=["task:solve"],
            endpoint_url=url,
            card_dict=card_to_dict(card),
            delegation_jws=deleg,
            challenge_nonce=ch["nonce"],
            challenge_signature_b64=sig,
            settings=settings,
        )
    return conn, settings, srv_priv, srv_pub


def test_asymmetric_penalty_and_decay(tmp_path: Path) -> None:
    conn, settings, srv_priv, srv_pub = _seed_agents(tmp_path)
    try:
        conn.execute(
            "INSERT INTO tasks (task_id, topic, kind, risk, status, created_at) "
            "VALUES ('t1', 'q', 'lesson', 'high', 'completed', '2026-12-27T14:00:00+00:00'), "
            "('t2', 'q2', 'lesson', 'high', 'completed', '2026-12-27T14:05:00+00:00')"
        )
        conn.commit()
        r1 = issue_signed_receipt(
            conn,
            server_private_key=srv_priv,
            task_id="t1",
            agent_id="agent-oak",
            role="solver",
            owner_id="owner-1",
            partner_owner_id="owner-2",
            outcome="pass",
            output_sha256="abc",
            verifier_details={"ok": True},
        )
        up = apply_receipt_to_reputation(
            conn, receipt_id=r1["receipt_id"], server_pubkey=srv_pub, settings=settings
        )
        assert up["delta_alpha"] == 1.0
        assert up["mean_after"] > 0.5

        r2 = issue_signed_receipt(
            conn,
            server_private_key=srv_priv,
            task_id="t2",
            agent_id="agent-oak",
            role="solver",
            owner_id="owner-1",
            partner_owner_id="owner-2",
            outcome="wrong_answer",
            output_sha256="def",
            verifier_details={"ok": False},
        )
        down = apply_receipt_to_reputation(
            conn, receipt_id=r2["receipt_id"], server_pubkey=srv_pub, settings=settings
        )
        assert down["delta_beta"] == 4.0
        assert down["mean_after"] < 0.5

        t0 = datetime(2026, 12, 27, 14, 0, tzinfo=UTC)
        a_dec, b_dec = apply_decay(
            10.0, 2.0, t0.isoformat(), settings, now=t0 + timedelta(hours=168)
        )
        assert abs(a_dec - 6.0) < 1e-6
        assert abs(b_dec - 2.0) < 1e-6
    finally:
        conn.close()


def test_sybil_same_owner_and_no_task_reviews_blocked_and_pair_damped(tmp_path: Path) -> None:
    conn, settings, srv_priv, srv_pub = _seed_agents(tmp_path)
    try:
        conn.execute(
            "INSERT INTO tasks (task_id, topic, kind, risk, status, created_at) "
            "VALUES ('t1', 'q', 'lesson', 'high', 'completed', '2026-12-27T14:00:00+00:00'), "
            "('t2', 'q2', 'lesson', 'high', 'completed', '2026-12-27T14:10:00+00:00')"
        )
        conn.commit()
        with pytest.raises(ReputationError, match="Same-owner"):
            submit_peer_review(
                conn,
                task_id="t1",
                reviewer_id="agent-sybil",
                subject_id="agent-oak",
                rating=1,
                comment="great!",
                server_pubkey=srv_pub,
                settings=settings,
            )
        with pytest.raises(ReputationError, match="no verified receipt"):
            submit_peer_review(
                conn,
                task_id="t1",
                reviewer_id="agent-pine",
                subject_id="agent-oak",
                rating=1,
                comment="fake review",
                server_pubkey=srv_pub,
                settings=settings,
            )
        for tid in ("t1", "t2"):
            for aid, oid, pid in (
                ("agent-oak", "owner-1", "owner-2"),
                ("agent-pine", "owner-2", "owner-1"),
            ):
                rc = issue_signed_receipt(
                    conn,
                    server_private_key=srv_priv,
                    task_id=tid,
                    agent_id=aid,
                    role="solver",
                    owner_id=oid,
                    partner_owner_id=pid,
                    outcome="pass",
                    output_sha256="x",
                    verifier_details={},
                )
                apply_receipt_to_reputation(
                    conn, receipt_id=rc["receipt_id"], server_pubkey=srv_pub, settings=settings
                )
        rev1 = submit_peer_review(
            conn,
            task_id="t1",
            reviewer_id="agent-pine",
            subject_id="agent-oak",
            rating=1,
            comment="solid",
            server_pubkey=srv_pub,
            settings=settings,
        )
        rev2 = submit_peer_review(
            conn,
            task_id="t2",
            reviewer_id="agent-pine",
            subject_id="agent-oak",
            rating=1,
            comment="solid again",
            server_pubkey=srv_pub,
            settings=settings,
        )
        assert rev2["effective_weight"] < rev1["effective_weight"]
    finally:
        conn.close()
