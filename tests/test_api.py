"""Integration tests for FastAPI REST API, signed requests, replay blocks, and A2A cards."""

from __future__ import annotations

import json
from pathlib import Path

from a2a.types import AgentCard, AgentInterface, AgentProvider, AgentSkill
from fastapi.testclient import TestClient

from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.identity import (
    card_from_dict,
    card_to_dict,
    generate_keypair,
    issue_delegation,
    pubkey_to_b64,
    sign_agent_card,
    sign_challenge,
    sign_request,
    verify_agent_card,
)


def _test_app(tmp_path: Path) -> tuple[TestClient, str]:
    token = "test-admin-secret-token"
    settings = Settings(
        db_path=tmp_path / "api.db",
        keys_dir=tmp_path / "keys",
        admin_token=token,
        gemini_api_key="",
        gemini_model="",
        public_base_url="http://testserver",
    )
    app = create_app(settings)
    return TestClient(app), token


def test_health_no_secrets_and_signed_a2a_cards(tmp_path: Path) -> None:
    client, token = _test_app(tmp_path)
    with client:
        h = client.get("/api/health")
        assert h.status_code == 200
        data = h.json()
        assert data["agent_count"] == 3
        assert token not in json.dumps(data)

        coord = client.get("/.well-known/agent-card.json")
        assert coord.status_code == 200
        assert coord.json()["signatures"]

        planner_card = client.get("/agents/planner-alpha/.well-known/agent-card.json")
        assert planner_card.status_code == 200
        parsed = card_from_dict(planner_card.json())
        assert parsed.name == "Planner-Alpha"
        assert parsed.signatures


def test_admin_auth_signed_request_replay_and_canary(tmp_path: Path) -> None:
    client, token = _test_app(tmp_path)
    with client:
        o_priv, o_pub = generate_keypair()
        assert (
            client.post(
                "/api/owners",
                json={"owner_id": "test-org", "pubkey_b64": pubkey_to_b64(o_pub)},
            ).status_code
            == 401
        )
        adm = {"Authorization": f"Bearer {token}"}
        r_own = client.post(
            "/api/owners",
            headers=adm,
            json={
                "owner_id": "test-org",
                "display_name": "Test Org",
                "pubkey_b64": pubkey_to_b64(o_pub),
            },
        )
        assert r_own.status_code == 200

        a_priv, a_pub = generate_keypair()
        a_pub_b64 = pubkey_to_b64(a_pub)
        ch = client.post("/api/challenges", json={"subject_id": "bot-cedar"}).json()
        ch_sig = sign_challenge(a_priv, ch["nonce"], "bot-cedar", "register", ch["expires_at"])
        deleg = issue_delegation(
            o_priv,
            owner_id="test-org",
            agent_id="bot-cedar",
            agent_name="Cedar-Verifier",
            agent_pubkey_b64=a_pub_b64,
            skills=["math_solving"],
            permissions=["task:solve"],
        )
        ep = "http://127.0.0.1:9999/agents/bot-cedar"
        card = sign_agent_card(
            AgentCard(
                name="Cedar-Verifier",
                description="Solves math.",
                supported_interfaces=[
                    AgentInterface(url=ep, protocol_binding="JSONRPC", protocol_version="1.0")
                ],
                provider=AgentProvider(organization="Test Org"),
                version="1.0.0",
                skills=[AgentSkill(id="math_solving", name="Solve", description="Solve")],
            ),
            a_priv,
            kid="bot-cedar",
        )
        verify_agent_card(card, a_pub, expected_kid="bot-cedar")
        reg = client.post(
            "/api/agents/register",
            json={
                "agent_id": "bot-cedar",
                "owner_id": "test-org",
                "name": "Cedar-Verifier",
                "pubkey_b64": a_pub_b64,
                "skills": ["math_solving"],
                "permissions": ["task:solve"],
                "endpoint_url": ep,
                "card": card_to_dict(card),
                "delegation_jws": deleg,
                "challenge_nonce": ch["nonce"],
                "challenge_signature_b64": ch_sig,
            },
        )
        assert reg.status_code == 200, reg.text

        # Valid signed request succeeds; exact replay fails!
        hdrs = sign_request(
            a_priv,
            agent_id="bot-cedar",
            method="POST",
            path_and_query="/api/agents/verify-request",
            body=b"{}",
        )
        assert (
            client.post("/api/agents/verify-request", headers=hdrs, content=b"{}").status_code
            == 200
        )
        assert (
            client.post("/api/agents/verify-request", headers=hdrs, content=b"{}").status_code
            == 401
        )

        # Forged signature fails!
        wrong_priv, _ = generate_keypair()
        bad_hdrs = sign_request(
            wrong_priv,
            agent_id="bot-cedar",
            method="POST",
            path_and_query="/api/agents/verify-request",
            body=b"{}",
        )
        assert (
            client.post("/api/agents/verify-request", headers=bad_hdrs, content=b"{}").status_code
            == 401
        )

        # Canary submission via public API
        canary = client.post(
            "/api/tasks/canary", json={"target_agent_id": "bot-cedar", "seed": 11}
        ).json()
        body_bytes = json.dumps(
            {
                "solution": {
                    "problem_id": canary["problem"]["problem_id"],
                    "steps": ["bad guess"],
                    "answer_expr": "0",
                    "roots": ["999"],
                }
            }
        ).encode("utf-8")
        sub_hdrs = {
            **sign_request(
                a_priv,
                agent_id="bot-cedar",
                method="POST",
                path_and_query=f"/api/tasks/{canary['task_id']}/submit",
                body=body_bytes,
            ),
            "Content-Type": "application/json",
        }
        sub = client.post(
            f"/api/tasks/{canary['task_id']}/submit", headers=sub_hdrs, content=body_bytes
        )
        assert sub.status_code == 200, sub.text
        assert sub.json()["verification"]["outcome"] == "canary_fail"
        assert sub.json()["reputation"]["delta_beta"] == 5.0

        # Audit chain stays valid
        audit = client.get("/api/audit/verify").json()
        assert audit["ok"] is True
        assert audit["count"] >= 5

        # Emergency stop & resume
        assert client.post("/api/control/emergency-stop", headers=adm, json={}).status_code == 200
        assert client.get("/api/health").json()["emergency_stop"] is True
        assert client.post("/api/control/resume", headers=adm).status_code == 200
        assert client.get("/api/health").json()["emergency_stop"] is False

        # Attack lab endpoint rejects unauthenticated callers and invalid names
        assert (
            client.post("/api/lab/run-attack", json={"attack": "impersonation"}).status_code == 401
        )
        assert (
            client.post(
                "/api/lab/run-attack", headers=adm, json={"attack": "drop_tables"}
            ).status_code
            == 422
        )
