"""Unit tests for owner approval, homoglyph/edit-distance lookalikes, and revocation cascade."""

from __future__ import annotations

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
from agentnet.registry import (
    RegistryError,
    approve_owner,
    issue_challenge,
    normalize_name_skeleton,
    register_agent,
    revoke_owner,
)


def _register_helper(conn, owner_id, owner_priv, agent_id, name, settings):
    a_priv, a_pub = generate_keypair()
    a_pub_b64 = pubkey_to_b64(a_pub)
    url = f"http://127.0.0.1:8000/agents/{agent_id}/a2a"
    ch = issue_challenge(conn, subject_id=agent_id, purpose="register")
    ch_sig = sign_challenge(a_priv, ch["nonce"], agent_id, "register", ch["expires_at"])
    deleg = issue_delegation(
        owner_priv,
        owner_id=owner_id,
        agent_id=agent_id,
        agent_name=name,
        agent_pubkey_b64=a_pub_b64,
        skills=["lesson_planning"],
        permissions=["task:plan"],
    )
    card = sign_agent_card(
        AgentCard(
            name=name,
            description="Test planning agent.",
            supported_interfaces=[
                AgentInterface(url=url, protocol_binding="HTTP+JSON", protocol_version="1.0")
            ],
            provider=AgentProvider(organization=owner_id),
            version="1.0.0",
            skills=[AgentSkill(id="lesson_planning", name="Plan", description="Plans")],
        ),
        a_priv,
        kid=agent_id,
    )
    return register_agent(
        conn,
        agent_id=agent_id,
        owner_id=owner_id,
        name=name,
        pubkey_b64=a_pub_b64,
        skills=["lesson_planning"],
        permissions=["task:plan"],
        endpoint_url=url,
        card_dict=card_to_dict(card),
        delegation_jws=deleg,
        challenge_nonce=ch["nonce"],
        challenge_signature_b64=ch_sig,
        settings=settings,
    )


def test_lookalike_homoglyph_and_typosquat_blocked(tmp_path: Path) -> None:
    db_file = tmp_path / "reg.db"
    init_db(db_file)
    conn = connect(db_file)
    settings = Settings(db_path=db_file)
    try:
        o_priv, o_pub = generate_keypair()
        approve_owner(
            conn,
            owner_id="aurora-edu",
            display_name="Aurora",
            pubkey_b64=pubkey_to_b64(o_pub),
            approved_by="admin",
        )
        profile = _register_helper(
            conn, "aurora-edu", o_priv, "planner-1", "Planner-Alpha", settings
        )
        assert profile["verified_identity"] is True
        assert profile["reputation"]["mean"] == 0.5

        # Cyrillic homoglyph е/а lookalike
        assert normalize_name_skeleton("Plann\u0435r-Alph\u0430") == normalize_name_skeleton(
            "Planner-Alpha"
        )
        with pytest.raises(RegistryError, match="homoglyph"):
            _register_helper(
                conn, "aurora-edu", o_priv, "imp-1", "Plann\u0435r-Alph\u0430", settings
            )

        # Edit-distance typosquat
        with pytest.raises(RegistryError, match="too similar"):
            _register_helper(conn, "aurora-edu", o_priv, "imp-2", "Planer-Alpha", settings)
    finally:
        conn.close()


def test_owner_revocation_cascades_to_agents(tmp_path: Path) -> None:
    db_file = tmp_path / "rev.db"
    init_db(db_file)
    conn = connect(db_file)
    settings = Settings(db_path=db_file)
    try:
        o_priv, o_pub = generate_keypair()
        approve_owner(
            conn,
            owner_id="meridian",
            display_name="Meridian",
            pubkey_b64=pubkey_to_b64(o_pub),
            approved_by="admin",
        )
        _register_helper(conn, "meridian", o_priv, "writer-oak", "Writer-Oak", settings)
        _register_helper(conn, "meridian", o_priv, "writer-pine", "Writer-Pine", settings)
        res = revoke_owner(conn, owner_id="meridian", actor_id="admin", reason="compromised")
        assert set(res["revoked_agents"]) == {"writer-oak", "writer-pine"}
        row = conn.execute("SELECT status FROM agents WHERE agent_id = 'writer-oak'").fetchone()
        assert row["status"] == "revoked"
    finally:
        conn.close()
