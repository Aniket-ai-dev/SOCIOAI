"""Comprehensive release-audit regression & tenant-isolation matrix (Phases 4-7 + legacy APIs)."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.db import connect, utc_now, utc_now_iso
from agentnet.missions.mock_provider import make_mock_invoker
from agentnet.missions.orchestrator import execute_mission
from agentnet.missions.service import create_mission, decide_mission_approval, plan_mission
from agentnet.reputation import issue_signed_receipt


@pytest.mark.asyncio
async def test_legacy_task_and_decision_privacy_matrix(tmp_path: Path) -> None:
    admin_tok = "audit-adm-tok"
    cfg = Settings(
        app_env="development",
        db_path=tmp_path / "priv.db",
        keys_dir=tmp_path / "pk",
        dev_auth_enabled=True,
        admin_token=admin_tok,
    )
    app = create_app(cfg)
    with TestClient(app) as alice, TestClient(app) as bob, TestClient(app) as anon:
        ua = alice.post(
            "/api/auth/dev-login", json={"display_name": "Alice", "email": "alice@dev.local"}
        ).json()["user"]
        ub = bob.post(
            "/api/auth/dev-login", json={"display_name": "Bob", "email": "bob@dev.local"}
        ).json()["user"]
        ha = {"X-CSRF-Token": ua["csrf_token"]}
        hb = {"X-CSRF-Token": ub["csrf_token"]}

        ws_a = alice.post("/api/workspaces", headers=ha, json={"name": "AliceVault"}).json()[
            "workspace_id"
        ]
        ws_b = bob.post("/api/workspaces", headers=hb, json={"name": "BobFort"}).json()[
            "workspace_id"
        ]

        # Seed 1 standalone legacy task (for /study/) + 1 private workspace education mission!
        conn = connect(cfg.db_path)
        try:
            ts = utc_now_iso()
            conn.execute(
                "INSERT INTO tasks (task_id, topic, kind, risk, status, created_at) "
                "VALUES ('tsk_legacy_pub', 'PUBLIC_STUDY_TOPIC', 'lesson', 'high', 'completed', ?)",
                (ts,),
            )
            conn.execute(
                "INSERT INTO decision_logs (decision_id, task_id, stage, required_skill, "
                "selected_agent_id, mode, candidates_json, reason, created_at) "
                "VALUES ('dec_leg_1', 'tsk_legacy_pub', 'solve', 'math_solving', "
                "'solver-gamma', 'exploit', '[]', 'PUBLIC_STUDY_DECISION', ?)",
                (ts,),
            )
            conn.commit()

            m = create_mission(
                conn,
                workspace_id=ws_a,
                user_id=ua["user_id"],
                title="Private Algebra Lesson",
                description="SECRET_WORKSPACE_TOPIC_9911 quadratic factoring",
                task_type="education",
            )
            plan_mission(conn, mission_id=m["mission_id"], workspace_id=ws_a, user_id=ua["user_id"])
            decide_mission_approval(
                conn,
                mission_id=m["mission_id"],
                workspace_id=ws_a,
                user_id=ua["user_id"],
                decision="approved",
            )
            done = await execute_mission(
                conn,
                engine=app.state.engine,
                invoker=make_mock_invoker("valid"),
                mission_id=m["mission_id"],
                workspace_id=ws_a,
                actor_id="audit-test",
                provider_mode="deterministic_mock",
            )
            assert done["status"] == "completed"
            link_row = conn.execute(
                "SELECT task_id FROM mission_task_links WHERE mission_id = ?", (m["mission_id"],)
            ).fetchone()
            assert link_row is not None
            priv_task_id = str(link_row["task_id"])
        finally:
            conn.close()

        # Anonymous sees legacy /study/ task + legacy decision, NEVER Alice's private mission!
        anon_tasks = json.dumps(anon.get("/api/tasks").json())
        assert "PUBLIC_STUDY_TOPIC" in anon_tasks
        assert "SECRET_WORKSPACE_TOPIC_9911" not in anon_tasks
        assert priv_task_id not in anon_tasks
        assert anon.get(f"/api/tasks/{priv_task_id}").status_code == 404
        assert anon.get("/api/tasks/tsk_legacy_pub").status_code == 200

        # Bob (member of ws_b only) ALSO cannot read or stop Alice's private task!
        bob_tasks = json.dumps(bob.get("/api/tasks").json())
        assert "SECRET_WORKSPACE_TOPIC_9911" not in bob_tasks
        assert bob.get(f"/api/tasks/{priv_task_id}").status_code == 404
        assert (
            bob.post(
                f"/api/tasks/{priv_task_id}/stop",
                headers=hb,
                json={"reason": "cross-ws sabotage"},
            ).status_code
            == 403
        )

        # Decisions endpoint strictly filters out Alice's private decision from anon & Bob!
        assert "SECRET_WORKSPACE_TOPIC_9911" not in json.dumps(anon.get("/api/decisions").json())
        assert priv_task_id not in json.dumps(anon.get("/api/decisions").json())
        assert priv_task_id not in json.dumps(bob.get("/api/decisions").json())
        assert bob.get(f"/api/decisions?task_id={priv_task_id}").json() == []
        assert "PUBLIC_STUDY_DECISION" in json.dumps(anon.get("/api/decisions").json())

        # Public audit log excludes workspace-tagged task/receipt/reputation/discovery entries!
        pub_audit = json.dumps(anon.get("/api/audit").json())
        assert "SECRET_WORKSPACE_TOPIC_9911" not in pub_audit
        assert priv_task_id not in pub_audit
        assert ws_a not in pub_audit

        # Alice DOES see her own task and decisions; ADMIN_TOKEN retains full ops access.
        alice_tasks = json.dumps(alice.get("/api/tasks").json())
        assert "SECRET_WORKSPACE_TOPIC_9911" in alice_tasks
        assert alice.get(f"/api/tasks/{priv_task_id}").status_code == 200
        assert priv_task_id in json.dumps(alice.get("/api/decisions").json())
        assert priv_task_id in json.dumps(
            anon.get("/api/tasks", headers={"Authorization": f"Bearer {admin_tok}"}).json()
        )

        # Shared workforce agent sabotage blocked (default 'usable' access != 'admin')!
        sabotage = bob.patch(
            f"/api/workspaces/{ws_b}/workforce/agents/solver-gamma",
            headers=hb,
            json={"availability": "offline"},
        )
        assert sabotage.status_code == 403

        # Expired session rejected cleanly (401) across Phase 5-7 endpoints!
        conn = connect(cfg.db_path)
        try:
            past = utc_now_iso(utc_now() - timedelta(hours=2))
            conn.execute(
                "UPDATE user_sessions SET expires_at = ? WHERE user_id = ?", (past, ub["user_id"])
            )
            conn.commit()
        finally:
            conn.close()
        assert bob.get(f"/api/workspaces/{ws_b}/town").status_code == 401
        assert bob.get(f"/api/workspaces/{ws_b}/resources").status_code == 401
        assert bob.get(f"/api/workspaces/{ws_b}/governance/settings").status_code == 401


def test_marketplace_replay_privacy_and_inter_civ_target_consent(tmp_path: Path) -> None:
    cfg = Settings(
        app_env="development",
        db_path=tmp_path / "mkt_aud.db",
        keys_dir=tmp_path / "mak",
        dev_auth_enabled=True,
    )
    app = create_app(cfg)
    with TestClient(app) as prov, TestClient(app) as req:
        up = prov.post(
            "/api/auth/dev-login", json={"display_name": "Prov", "email": "prov@dev.local"}
        ).json()["user"]
        ur = req.post(
            "/api/auth/dev-login", json={"display_name": "Req", "email": "req@dev.local"}
        ).json()["user"]
        hp = {"X-CSRF-Token": up["csrf_token"]}
        hr = {"X-CSRF-Token": ur["csrf_token"]}

        ws_p = prov.post("/api/workspaces", headers=hp, json={"name": "ProvCiv"}).json()[
            "workspace_id"
        ]
        ws_r = req.post("/api/workspaces", headers=hr, json={"name": "ReqCiv"}).json()[
            "workspace_id"
        ]
        prov.patch(
            f"/api/workspaces/{ws_p}/civilization",
            headers=hp,
            json={"visibility": "public_directory"},
        )
        req.patch(
            f"/api/workspaces/{ws_r}/governance/settings",
            headers=hr,
            json={"allow_inter_civ": True},
        )
        # Target (ProvCiv) has allow_inter_civ=False by default -> unsolicited invite blocked (403)!
        unsolicited = req.post(
            f"/api/workspaces/{ws_r}/governance/collaborations",
            headers=hr,
            json={"target_workspace_id": ws_p, "scope": {}},
        )
        assert unsolicited.status_code == 403

        # Public listing omits foreign created_by; counterparty offer omits requester_user_id!
        lst = prov.post(
            f"/api/workspaces/{ws_p}/marketplace/listings",
            headers=hp,
            json={
                "agent_id": "solver-gamma",
                "title": "Public Math",
                "description": "Verify roots",
                "resource_type": "compute_units",
                "price_units": 0,
                "visibility": "network_public",
            },
        ).json()
        req_listings = req.get(f"/api/workspaces/{ws_r}/marketplace/listings").json()
        assert len(req_listings) == 1
        assert "created_by" not in req_listings[0]

        o1 = req.post(
            f"/api/workspaces/{ws_r}/marketplace/offers",
            headers=hr,
            json={
                "listing_id": lst["listing_id"],
                "scope_summary": "Agr 1",
                "offered_resource_type": "compute_units",
                "offered_units": 0,
            },
        ).json()
        o2 = req.post(
            f"/api/workspaces/{ws_r}/marketplace/offers",
            headers=hr,
            json={
                "listing_id": lst["listing_id"],
                "scope_summary": "Agr 2",
                "offered_resource_type": "compute_units",
                "offered_units": 0,
            },
        ).json()
        prov_ov = prov.get(f"/api/workspaces/{ws_p}/marketplace/overview").json()
        assert all("requester_user_id" not in o for o in prov_ov["offers"])

        a1 = prov.post(
            f"/api/workspaces/{ws_p}/marketplace/offers/{o1['offer_id']}/decide",
            headers=hp,
            json={"decision": "accept"},
        ).json()["agreement"]["agreement_id"]
        a2 = prov.post(
            f"/api/workspaces/{ws_p}/marketplace/offers/{o2['offer_id']}/decide",
            headers=hp,
            json={"decision": "accept"},
        ).json()["agreement"]["agreement_id"]

        # Create 1 completed mission + signed receipt -> bind a1 ok, replay a2 -> 409!
        conn = connect(cfg.db_path)
        try:
            m = create_mission(
                conn,
                workspace_id=ws_p,
                user_id=up["user_id"],
                title="Shared Proof",
                description="Solve x=1",
            )
            ts = utc_now_iso()
            conn.execute(
                "UPDATE missions SET status = 'completed', finished_at = ? WHERE mission_id = ?",
                (ts, m["mission_id"]),
            )
            conn.execute(
                "INSERT INTO tasks (task_id, topic, kind, risk, status, created_at) "
                "VALUES ('tsk_rep_chk', 'x=1', 'direct', 'high', 'completed', ?)",
                (ts,),
            )
            conn.execute(
                "INSERT INTO mission_task_links (mission_id, task_id, stage_role, created_at) "
                "VALUES (?, 'tsk_rep_chk', 'solver', ?)",
                (m["mission_id"], ts),
            )
            conn.commit()
            rcpt = issue_signed_receipt(
                conn,
                server_private_key=app.state.engine.server_private_key,
                task_id="tsk_rep_chk",
                agent_id="solver-gamma",
                role="solver",
                owner_id="vertex-math",
                partner_owner_id="aurora-edu",
                outcome="pass",
                output_sha256="d" * 64,
                verifier_details={},
                workspace_id=ws_p,
            )
            mid = m["mission_id"]
        finally:
            conn.close()

        ok1 = prov.post(
            f"/api/workspaces/{ws_p}/marketplace/agreements/{a1}/complete",
            headers=hp,
            json={"mission_id": mid, "receipt_id": rcpt["receipt_id"]},
        )
        assert ok1.status_code == 200
        replay2 = prov.post(
            f"/api/workspaces/{ws_p}/marketplace/agreements/{a2}/complete",
            headers=hp,
            json={"mission_id": mid, "receipt_id": rcpt["receipt_id"]},
        )
        assert replay2.status_code == 409

        # Revoked session rejected cleanly.
        prov.post("/api/auth/logout", headers=hp)
        assert prov.get(f"/api/workspaces/{ws_p}/marketplace/overview").status_code == 401
