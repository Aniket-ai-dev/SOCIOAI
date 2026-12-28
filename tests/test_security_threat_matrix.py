"""Cross-cutting Security & Threat Matrix covering Phases 4–7 isolation, RBAC, & privacy."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from agentnet.audit import append_event
from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.db import connect


def test_cross_workspace_threat_matrix_and_private_audit_redaction(tmp_path: Path) -> None:
    cfg = Settings(
        app_env="development",
        db_path=tmp_path / "sec.db",
        keys_dir=tmp_path / "sk",
        dev_auth_enabled=True,
        admin_token="sec-adm",
    )
    app = create_app(cfg)
    with (
        TestClient(app) as alice,
        TestClient(app) as viewer,
        TestClient(app) as bob,
        TestClient(app) as anon,
    ):
        ua = alice.post(
            "/api/auth/dev-login", json={"display_name": "Alice", "email": "alice@dev.local"}
        ).json()["user"]
        uv = viewer.post(
            "/api/auth/dev-login", json={"display_name": "Viewer", "email": "v@dev.local"}
        ).json()["user"]
        ub = bob.post(
            "/api/auth/dev-login", json={"display_name": "Bob", "email": "bob@dev.local"}
        ).json()["user"]
        ha = {"X-CSRF-Token": ua["csrf_token"]}
        hv = {"X-CSRF-Token": uv["csrf_token"]}
        hb = {"X-CSRF-Token": ub["csrf_token"]}

        ws_a = alice.post("/api/workspaces", headers=ha, json={"name": "SecretFort"}).json()[
            "workspace_id"
        ]
        # Add viewer with strictly read-only role to ws_a.
        alice.post(
            f"/api/workspaces/{ws_a}/members",
            headers=ha,
            json={"user_id": uv["user_id"], "role": "viewer"},
        )

        # 1. Unauthenticated blocked on every Phase 5–7 endpoint (401).
        for path in (
            f"/api/workspaces/{ws_a}/civilization",
            f"/api/workspaces/{ws_a}/town",
            f"/api/workspaces/{ws_a}/resources",
            f"/api/workspaces/{ws_a}/resources/ledger",
            f"/api/workspaces/{ws_a}/contributions",
            f"/api/workspaces/{ws_a}/marketplace/overview",
            f"/api/workspaces/{ws_a}/workforce/agents",
            f"/api/workspaces/{ws_a}/governance/settings",
            f"/api/workspaces/{ws_a}/governance/proposals",
            f"/api/workspaces/{ws_a}/governance/security-summary",
        ):
            assert anon.get(path).status_code == 401, path
            assert bob.get(path).status_code == 403, path

        # 2. CSRF required on mutations (403 without token).
        assert (
            alice.post(
                f"/api/workspaces/{ws_a}/resources/allocate",
                json={
                    "resource_type": "materials",
                    "amount_units": 50,
                    "reason": "no csrf",
                    "source_ref": "x",
                },
            ).status_code
            == 403
        )

        # 3. Privilege escalation blocked: viewer CANNOT allocate, transfer, upgrade, or govern!
        assert (
            viewer.post(
                f"/api/workspaces/{ws_a}/resources/allocate",
                headers=hv,
                json={
                    "resource_type": "materials",
                    "amount_units": 50,
                    "reason": "priv esc",
                    "source_ref": "ref-x",
                },
            ).status_code
            == 403
        )
        assert (
            viewer.post(
                f"/api/workspaces/{ws_a}/town/buildings/town_hall/upgrade",
                headers=hv,
                json={},
            ).status_code
            == 403
        )
        assert (
            viewer.patch(
                f"/api/workspaces/{ws_a}/governance/settings",
                headers=hv,
                json={"quorum_count": 1},
            ).status_code
            == 403
        )
        assert (
            viewer.post(
                f"/api/workspaces/{ws_a}/governance/proposals",
                headers=hv,
                json={
                    "proposal_type": "agent_conduct",
                    "title": "Blocked viewer proposal",
                    "description": "Should fail",
                },
            ).status_code
            == 403
        )

        # 4. Private task.started tagged with workspace_id NEVER leaks on public /api/audit!
        conn = connect(cfg.db_path)
        try:
            append_event(
                conn,
                "task.started",
                "human",
                {
                    "task_id": "tsk_priv_1",
                    "topic": "TOP_SECRET_CONFIDENTIAL_MISSION_TOPIC",
                    "workspace_id": ws_a,
                },
            )
            conn.commit()
        finally:
            conn.close()

        pub_audit = json.dumps(anon.get("/api/audit").json())
        assert "TOP_SECRET_CONFIDENTIAL_MISSION_TOPIC" not in pub_audit
        assert ws_a not in pub_audit

        pub_poll = json.dumps(anon.get("/api/events/poll?since_seq=0").json())
        assert "TOP_SECRET_CONFIDENTIAL_MISSION_TOPIC" not in pub_poll

        # Bob's workspace Trust Observatory audit report must ALSO exclude Alice's private topic!
        ws_b = bob.post("/api/workspaces", headers=hb, json={"name": "BobIsland"}).json()[
            "workspace_id"
        ]
        bob_audit = json.dumps(bob.get(f"/api/workspaces/{ws_b}/trust/audit").json())
        assert "TOP_SECRET_CONFIDENTIAL_MISSION_TOPIC" not in bob_audit

        # Alice's own workspace audit report DOES show her workspace-scoped task.started event.
        alice_audit = json.dumps(alice.get(f"/api/workspaces/{ws_a}/trust/audit").json())
        assert "TOP_SECRET_CONFIDENTIAL_MISSION_TOPIC" in alice_audit
