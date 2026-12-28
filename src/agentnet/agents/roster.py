"""Default honest agent roster bootstrapped through the real registry & crypto pipeline."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from a2a.types import AgentCard
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from agentnet.agents.common import AgentSpec, build_signed_agent_card
from agentnet.agents.planner import PLANNER_SPEC
from agentnet.agents.solver import SOLVER_SPEC
from agentnet.agents.writer import WRITER_SPEC
from agentnet.config import Settings
from agentnet.identity import (
    card_to_dict,
    issue_delegation,
    load_or_create_keypair_from_env_or_file,
    pubkey_to_b64,
    sign_challenge,
)
from agentnet.registry import approve_owner, issue_challenge, register_agent

DEFAULT_SPECS: tuple[AgentSpec, ...] = (PLANNER_SPEC, WRITER_SPEC, SOLVER_SPEC)


@dataclass(frozen=True)
class BootstrappedAgent:
    spec: AgentSpec
    private_key: Ed25519PrivateKey
    endpoint_url: str
    signed_card: AgentCard


def bootstrap_default_agents(
    conn: sqlite3.Connection,
    settings: Settings,
) -> list[BootstrappedAgent]:
    """Create keys and register Planner/Writer/Solver via real owner approval, delegation & JWS.

    Reputation starts strictly at the neutral prior Beta(2, 2) with zero seeded task history.
    """
    bootstrapped: list[BootstrappedAgent] = []
    for spec in DEFAULT_SPECS:
        owner_priv, owner_pub = load_or_create_keypair_from_env_or_file(
            f"owner_{spec.owner_id}",
            settings.keys_dir / f"owner_{spec.owner_id}.pem",
            settings=settings,
        )
        agent_priv, agent_pub = load_or_create_keypair_from_env_or_file(
            f"agent_{spec.agent_id}",
            settings.keys_dir / f"agent_{spec.agent_id}.pem",
            settings=settings,
        )
        endpoint_url = f"{settings.public_base_url}/agents/{spec.agent_id}"
        signed_card = build_signed_agent_card(
            spec,
            rpc_url=endpoint_url,
            agent_private_key=agent_priv,
            provider_url=settings.public_base_url,
        )

        # Approve owner on first run via the real registry helper.
        owner_exists = conn.execute(
            "SELECT 1 FROM owners WHERE owner_id = ?", (spec.owner_id,)
        ).fetchone()
        if not owner_exists:
            approve_owner(
                conn,
                owner_id=spec.owner_id,
                display_name=spec.owner_display_name,
                pubkey_b64=pubkey_to_b64(owner_pub),
                approved_by="bootstrap-admin",
            )

        agent_exists = conn.execute(
            "SELECT 1 FROM agents WHERE agent_id = ?", (spec.agent_id,)
        ).fetchone()
        if not agent_exists:
            agent_pub_b64 = pubkey_to_b64(agent_pub)
            ch = issue_challenge(conn, subject_id=spec.agent_id, purpose="register")
            ch_sig = sign_challenge(
                agent_priv, ch["nonce"], spec.agent_id, "register", ch["expires_at"]
            )
            deleg_jws = issue_delegation(
                owner_priv,
                owner_id=spec.owner_id,
                agent_id=spec.agent_id,
                agent_name=spec.name,
                agent_pubkey_b64=agent_pub_b64,
                skills=[spec.skill_id],
                permissions=list(spec.permissions),
                ttl_hours=settings.delegation_max_ttl_hours,
            )
            register_agent(
                conn,
                agent_id=spec.agent_id,
                owner_id=spec.owner_id,
                name=spec.name,
                pubkey_b64=agent_pub_b64,
                skills=[spec.skill_id],
                permissions=list(spec.permissions),
                endpoint_url=endpoint_url,
                card_dict=card_to_dict(signed_card),
                delegation_jws=deleg_jws,
                challenge_nonce=ch["nonce"],
                challenge_signature_b64=ch_sig,
                settings=settings,
            )
        bootstrapped.append(
            BootstrappedAgent(
                spec=spec,
                private_key=agent_priv,
                endpoint_url=endpoint_url,
                signed_card=signed_card,
            )
        )
    return bootstrapped
