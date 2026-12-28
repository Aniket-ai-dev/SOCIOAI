"""Shared helpers, dynamic verdict computation, and report formatting for attack scripts."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any

import httpx
from a2a.types import AgentCard, AgentInterface, AgentProvider, AgentSkill
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from agentnet.config import load_env_files
from agentnet.identity import (
    card_to_dict,
    generate_keypair,
    issue_delegation,
    pubkey_to_b64,
    sign_agent_card,
    sign_challenge,
    sign_request,
)

UNCOVERED_THREATS = (
    "Stolen agent private key (impersonation possible until delegation expires or admin revokes).",
    "Compromised server or stolen ADMIN_TOKEN (can approve malicious owners or rewrite DB + "
    "hash chain without external anchoring).",
    "Colluding separately approved owners completing real tasks (damped and bounded, not reduced "
    "to zero — measured directly in B3).",
    "Subtle non-math prose hallucinations in lesson explanations (heuristics catch structure and "
    "math errors, not every nuance).",
)


@dataclass(frozen=True)
class AttackResult:
    attack_id: str
    name: str
    attempt: str
    network_response: str
    reason: str
    rep_before: str
    rep_after: str
    verdict: str  # computed dynamically: BLOCKED | PARTLY BLOCKED | GOT THROUGH


def compute_verdict(*, fully_blocked: bool, partially_mitigated: bool = False) -> str:
    """Compute attack verdict strictly from observed runtime outcomes."""
    if fully_blocked:
        return "BLOCKED"
    if partially_mitigated:
        return "PARTLY BLOCKED"
    return "GOT THROUGH"


def resolve_admin_token(cli_token: str | None) -> str:
    """Resolve ADMIN_TOKEN from CLI flag or local env (.env / .env.local)."""
    if cli_token:
        return cli_token.strip()
    load_env_files()
    token = os.getenv("ADMIN_TOKEN", "").strip()
    if not token:
        raise SystemExit(
            "ERROR: ADMIN_TOKEN is required to register invented test owners. "
            "Set ADMIN_TOKEN in .env.local or pass --admin-token."
        )
    return token


def get_rep_mean(client: httpx.Client, base_url: str, agent_id: str) -> float | None:
    resp = client.get(f"{base_url}/api/agents/{agent_id}")
    if resp.status_code != 200:
        return None
    return float(resp.json()["reputation"]["mean"])


def approve_test_owner(
    client: httpx.Client,
    base_url: str,
    admin_token: str,
    owner_id: str,
    display_name: str,
) -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    priv, pub = generate_keypair()
    resp = client.post(
        f"{base_url}/api/owners",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "owner_id": owner_id,
            "display_name": display_name,
            "pubkey_b64": pubkey_to_b64(pub),
        },
    )
    resp.raise_for_status()
    return priv, pub


def cleanup_test_owners(
    base_url: str, admin_token: str, owner_ids: list[str], *, enabled: bool
) -> None:
    """Optionally revoke temporary attack owners so dead :9999 agents don't linger."""
    if not owner_ids:
        return
    if not enabled:
        print(
            "\nTip: pass --cleanup to revoke temporary test owners/agents "
            f"({', '.join(owner_ids)}) after inspection."
        )
        return
    with httpx.Client(timeout=10.0) as client:
        for oid in owner_ids:
            client.post(
                f"{base_url.rstrip('/')}/api/owners/{oid}/revoke",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"reason": "Attack CLI --cleanup"},
            )
    print(f"\nCleaned up (revoked) temporary test owners: {', '.join(owner_ids)}")


def build_agent_card_dict(
    *,
    agent_id: str,
    name: str,
    owner_name: str,
    endpoint_url: str,
    skill_id: str,
    agent_priv: Ed25519PrivateKey,
) -> dict[str, Any]:
    card = AgentCard(
        name=name,
        description=f"Test agent {name} participating via public API.",
        supported_interfaces=[
            AgentInterface(
                url=endpoint_url.rstrip("/"),
                protocol_binding="JSONRPC",
                protocol_version="1.0",
            )
        ],
        provider=AgentProvider(organization=owner_name),
        version="1.0.0",
        skills=[AgentSkill(id=skill_id, name=skill_id, description=f"Handles {skill_id}.")],
    )
    return card_to_dict(sign_agent_card(card, agent_priv, kid=agent_id))


def register_via_public_api(
    client: httpx.Client,
    base_url: str,
    *,
    owner_id: str,
    owner_name: str,
    owner_priv: Ed25519PrivateKey,
    agent_id: str,
    name: str,
    skill_id: str = "math_solving",
    permission: str = "task:solve",
    endpoint_url: str | None = None,
    card_override: dict[str, Any] | None = None,
    omit_card_for_live_fetch: bool = False,
) -> tuple[httpx.Response, Ed25519PrivateKey]:
    a_priv, a_pub = generate_keypair()
    a_pub_b64 = pubkey_to_b64(a_pub)
    ep = (endpoint_url or f"http://127.0.0.1:9999/agents/{agent_id}").rstrip("/")

    ch = (
        client.post(
            f"{base_url}/api/challenges", json={"subject_id": agent_id, "purpose": "register"}
        )
        .raise_for_status()
        .json()
    )
    ch_sig = sign_challenge(a_priv, ch["nonce"], agent_id, "register", ch["expires_at"])
    deleg = issue_delegation(
        owner_priv,
        owner_id=owner_id,
        agent_id=agent_id,
        agent_name=name,
        agent_pubkey_b64=a_pub_b64,
        skills=[skill_id],
        permissions=[permission],
    )
    card_dict: dict[str, Any] | None
    if omit_card_for_live_fetch:
        card_dict = None
    elif card_override is not None:
        card_dict = card_override
    else:
        card_dict = build_agent_card_dict(
            agent_id=agent_id,
            name=name,
            owner_name=owner_name,
            endpoint_url=ep,
            skill_id=skill_id,
            agent_priv=a_priv,
        )
    resp = client.post(
        f"{base_url}/api/agents/register",
        json={
            "agent_id": agent_id,
            "owner_id": owner_id,
            "name": name,
            "pubkey_b64": a_pub_b64,
            "skills": [skill_id],
            "permissions": [permission],
            "endpoint_url": ep,
            "card": card_dict,
            "delegation_jws": deleg,
            "challenge_nonce": ch["nonce"],
            "challenge_signature_b64": ch_sig,
        },
    )
    return resp, a_priv


def signed_post(
    client: httpx.Client,
    base_url: str,
    path: str,
    *,
    agent_id: str,
    agent_priv: Ed25519PrivateKey,
    payload: dict[str, Any],
) -> tuple[httpx.Response, dict[str, str], bytes]:
    raw = json.dumps(payload).encode("utf-8")
    headers = {
        **sign_request(
            agent_priv,
            agent_id=agent_id,
            method="POST",
            path_and_query=path,
            body=raw,
        ),
        "Content-Type": "application/json",
    }
    resp = client.post(f"{base_url}{path}", headers=headers, content=raw)
    return resp, headers, raw


def print_report(title: str, results: list[AttackResult]) -> None:
    print("=" * 78)
    print(f"ATTACK REPORT: {title}")
    print("=" * 78)
    for r in results:
        print(f"\n[{r.attack_id}] {r.name}")
        print(f"  Attempt          : {r.attempt}")
        print(f"  Network response : {r.network_response}")
        print(f"  Reason           : {r.reason}")
        print(f"  Rep before/after : {r.rep_before} -> {r.rep_after}")
        print(f"  Computed result  : {r.verdict}")
    print("\n" + "-" * 78)
    print("Explicitly Uncovered Threats:")
    for item in UNCOVERED_THREATS:
        print(f"  - {item}")
    print("=" * 78)
