"""Unit tests for Beta LCB discovery, filtering exclusions, and bounded exploration."""

from __future__ import annotations

import random
from pathlib import Path

from a2a.types import AgentCard, AgentInterface, AgentProvider, AgentSkill

from agentnet.config import Settings
from agentnet.db import connect, init_db
from agentnet.discovery import discover_agent
from agentnet.identity import (
    card_to_dict,
    generate_keypair,
    issue_delegation,
    pubkey_to_b64,
    sign_agent_card,
    sign_challenge,
)
from agentnet.registry import approve_owner, issue_challenge, register_agent, set_agent_status


def _setup_two_writers(tmp_path: Path):
    db_file = tmp_path / "disc.db"
    init_db(db_file)
    conn = connect(db_file)
    settings = Settings(db_path=db_file, exploration_epsilon=1.0)
    o1_priv, o1_pub = generate_keypair()
    o2_priv, o2_pub = generate_keypair()
    approve_owner(
        conn,
        owner_id="owner-a",
        display_name="A",
        pubkey_b64=pubkey_to_b64(o1_pub),
        approved_by="adm",
    )
    approve_owner(
        conn,
        owner_id="owner-b",
        display_name="B",
        pubkey_b64=pubkey_to_b64(o2_pub),
        approved_by="adm",
    )
    for owner_id, o_priv, aid, name in (
        ("owner-a", o1_priv, "writer-trusted", "Writer-Trusted"),
        ("owner-b", o2_priv, "writer-rookie", "Writer-Rookie"),
    ):
        a_priv, a_pub = generate_keypair()
        pub_b64 = pubkey_to_b64(a_pub)
        url = f"http://127.0.0.1:8000/agents/{aid}/a2a"
        ch = issue_challenge(conn, subject_id=aid)
        sig = sign_challenge(a_priv, ch["nonce"], aid, "register", ch["expires_at"])
        deleg = issue_delegation(
            o_priv,
            owner_id=owner_id,
            agent_id=aid,
            agent_name=name,
            agent_pubkey_b64=pub_b64,
            skills=["lesson_writing"],
            permissions=["task:write"],
        )
        card = sign_agent_card(
            AgentCard(
                name=name,
                description="Writes lessons.",
                supported_interfaces=[
                    AgentInterface(url=url, protocol_binding="HTTP+JSON", protocol_version="1.0")
                ],
                provider=AgentProvider(organization=owner_id),
                version="1.0.0",
                skills=[AgentSkill(id="lesson_writing", name="Write", description="Write")],
            ),
            a_priv,
            kid=aid,
        )
        register_agent(
            conn,
            agent_id=aid,
            owner_id=owner_id,
            name=name,
            pubkey_b64=pub_b64,
            skills=["lesson_writing"],
            permissions=["task:write"],
            endpoint_url=url,
            card_dict=card_to_dict(card),
            delegation_jws=deleg,
            challenge_nonce=ch["nonce"],
            challenge_signature_b64=sig,
            settings=settings,
        )
    conn.execute(
        "UPDATE reputation_state SET alpha=10, beta=2, verified_passes=8 "
        "WHERE agent_id='writer-trusted'"
    )
    conn.execute(
        "INSERT INTO tasks (task_id, topic, kind, risk, status, created_at) "
        "VALUES ('t1', 'Quadratics', 'lesson', 'high', 'running', '2026-12-27T14:00:00+00:00')"
    )
    conn.commit()
    return conn, settings


def test_discovery_exploits_high_risk_and_explores_low_risk(tmp_path: Path) -> None:
    conn, settings = _setup_two_writers(tmp_path)
    try:
        dec_high = discover_agent(
            conn,
            task_id="t1",
            stage="write",
            required_skill="lesson_writing",
            required_permission="task:write",
            risk="high",
            settings=settings,
            rng=random.Random(0),
        )
        assert dec_high["mode"] == "exploit"
        assert dec_high["selected_agent_id"] == "writer-trusted"

        dec_low = discover_agent(
            conn,
            task_id="t1",
            stage="write",
            required_skill="lesson_writing",
            required_permission="task:write",
            risk="low",
            settings=settings,
            rng=random.Random(0),
        )
        assert dec_low["mode"] == "explore"
        assert dec_low["selected_agent_id"] == "writer-rookie"

        set_agent_status(conn, agent_id="writer-trusted", status="paused", actor_id="admin")
        dec_after_pause = discover_agent(
            conn,
            task_id="t1",
            stage="write",
            required_skill="lesson_writing",
            required_permission="task:write",
            risk="high",
            settings=settings,
        )
        assert dec_after_pause["selected_agent_id"] == "writer-rookie"
        paused_entry = next(
            c for c in dec_after_pause["candidates"] if c["agent_id"] == "writer-trusted"
        )
        assert paused_entry["eligible"] is False
        assert "paused" in (paused_entry["excluded_reason"] or "")
    finally:
        conn.close()
