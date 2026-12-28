"""Tests for Phase 5 Marketplace: escrow, immutable terms, receipt binding, disputes."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.db import connect, utc_now_iso
from agentnet.missions.service import create_mission, decide_mission_approval, plan_mission
from agentnet.reputation import issue_signed_receipt


def test_marketplace_full_lifecycle_immutability_and_dispute_authority(tmp_path: Path) -> None:
    cfg = Settings(
        app_env="development",
        db_path=tmp_path / "mkt.db",
        keys_dir=tmp_path / "mk",
        dev_auth_enabled=True,
    )
    app = create_app(cfg)
    with TestClient(app) as prov, TestClient(app) as req:
        p_user = prov.post(
            "/api/auth/dev-login", json={"display_name": "Prov", "email": "p@dev.local"}
        ).json()["user"]
        r_user = req.post(
            "/api/auth/dev-login", json={"display_name": "Req", "email": "r@dev.local"}
        ).json()["user"]
        hp = {"X-CSRF-Token": p_user["csrf_token"]}
        hr = {"X-CSRF-Token": r_user["csrf_token"]}

        ws_p = prov.post("/api/workspaces", headers=hp, json={"name": "ProviderCiv"}).json()[
            "workspace_id"
        ]
        ws_r = req.post("/api/workspaces", headers=hr, json={"name": "RequesterCiv"}).json()[
            "workspace_id"
        ]

        # Fund requester treasury with 100 compute_units (provider stays at 0).
        req.post(
            f"/api/workspaces/{ws_r}/resources/allocate",
            headers=hr,
            json={
                "resource_type": "compute_units",
                "amount_units": 100,
                "reason": "Marketplace budget",
                "source_ref": "mkt-seed-1",
            },
        )
        rep_before = {a["agent_id"]: a["reputation"] for a in prov.get("/api/agents").json()}

        # Provider publishes public listing for solver-gamma.
        lst = prov.post(
            f"/api/workspaces/{ws_p}/marketplace/listings",
            headers=hp,
            json={
                "agent_id": "solver-gamma",
                "title": "Independent Algebra Verification",
                "description": "Verify equation roots via SymPy",
                "capability_tags": ["math_solving"],
                "resource_type": "compute_units",
                "price_units": 40,
                "visibility": "network_public",
            },
        )
        assert lst.status_code == 200, lst.text
        listing_id = lst.json()["listing_id"]

        # Self-dealing blocked (provider cannot bid on own workspace listing!).
        self_deal = prov.post(
            f"/api/workspaces/{ws_p}/marketplace/offers",
            headers=hp,
            json={
                "listing_id": listing_id,
                "scope_summary": "Self deal attempt",
                "offered_resource_type": "compute_units",
                "offered_units": 40,
            },
        )
        assert self_deal.status_code == 403

        # Requester submits offer -> Provider accepts -> Escrow locked atomically!
        offer = req.post(
            f"/api/workspaces/{ws_r}/marketplace/offers",
            headers=hr,
            json={
                "listing_id": listing_id,
                "scope_summary": "Verify quadratic roots",
                "offered_resource_type": "compute_units",
                "offered_units": 40,
            },
        )
        assert offer.status_code == 200
        offer_id = offer.json()["offer_id"]
        acc = prov.post(
            f"/api/workspaces/{ws_p}/marketplace/offers/{offer_id}/decide",
            headers=hp,
            json={"decision": "accept"},
        )
        assert acc.status_code == 200, acc.text
        agr_id = acc.json()["agreement"]["agreement_id"]

        # Immutable agreement terms trigger blocks direct SQL tampering!
        conn = connect(cfg.db_path)
        try:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "UPDATE marketplace_agreements SET amount_units = 999 WHERE agreement_id = ?",
                    (agr_id,),
                )
            # Create a real completed mission + signed receipt for solver-gamma in ws_p.
            m = create_mission(
                conn,
                workspace_id=ws_p,
                user_id=p_user["user_id"],
                title="Contracted Math Proof",
                description="Solve x**2 - 4 = 0",
            )
            plan_mission(
                conn, mission_id=m["mission_id"], workspace_id=ws_p, user_id=p_user["user_id"]
            )
            decide_mission_approval(
                conn,
                mission_id=m["mission_id"],
                workspace_id=ws_p,
                user_id=p_user["user_id"],
                decision="approved",
            )
            ts = utc_now_iso()
            conn.execute(
                "UPDATE missions SET status = 'completed', finished_at = ? WHERE mission_id = ?",
                (ts, m["mission_id"]),
            )
            conn.execute(
                "INSERT INTO tasks (task_id, topic, kind, risk, status, created_at) "
                "VALUES ('tsk_mkt_1', 'x**2-4=0', 'direct', 'high', 'completed', ?)",
                (ts,),
            )
            conn.execute(
                "INSERT INTO mission_task_links (mission_id, task_id, stage_role, created_at) "
                "VALUES (?, 'tsk_mkt_1', 'solver', ?)",
                (m["mission_id"], ts),
            )
            conn.commit()
            wrong_agent_rcpt = issue_signed_receipt(
                conn,
                server_private_key=app.state.engine.server_private_key,
                task_id="tsk_mkt_1",
                agent_id="planner-alpha",
                role="planner",
                owner_id="aurora-edu",
                partner_owner_id="vertex-math",
                outcome="pass",
                output_sha256="b" * 64,
                verifier_details={},
            )
            valid_rcpt = issue_signed_receipt(
                conn,
                server_private_key=app.state.engine.server_private_key,
                task_id="tsk_mkt_1",
                agent_id="solver-gamma",
                role="solver",
                owner_id="vertex-math",
                partner_owner_id="aurora-edu",
                outcome="pass",
                output_sha256="c" * 64,
                verifier_details={"ok": True},
            )
            mid = m["mission_id"]
        finally:
            conn.close()

        # Receipt for WRONG agent is rejected (403)!
        bad_proof = prov.post(
            f"/api/workspaces/{ws_p}/marketplace/agreements/{agr_id}/complete",
            headers=hp,
            json={"mission_id": mid, "receipt_id": wrong_agent_rcpt["receipt_id"]},
        )
        assert bad_proof.status_code == 403

        # Valid Ed25519 receipt bound to exact mission + agent verifies delivery!
        good_proof = prov.post(
            f"/api/workspaces/{ws_p}/marketplace/agreements/{agr_id}/complete",
            headers=hp,
            json={"mission_id": mid, "receipt_id": valid_rcpt["receipt_id"]},
        )
        assert good_proof.status_code == 200, good_proof.text
        assert good_proof.json()["status"] == "verified"

        # Amendment: proposer cannot approve own amendment; counterparty can!
        amd = prov.post(
            f"/api/workspaces/{ws_p}/marketplace/agreements/{agr_id}/amendments",
            headers=hp,
            json={"summary": "Clarify format", "changes": {"format": "json"}},
        )
        assert amd.status_code == 200
        amd_id = amd.json()["amendments"][0]["amendment_id"]
        assert (
            prov.post(
                f"/api/workspaces/{ws_p}/marketplace/amendments/{amd_id}/decide",
                headers=hp,
                json={"decision": "accepted"},
            ).status_code
            == 403
        )
        assert (
            req.post(
                f"/api/workspaces/{ws_r}/marketplace/amendments/{amd_id}/decide",
                headers=hr,
                json={"decision": "accepted"},
            ).status_code
            == 200
        )

        # Open cross-workspace dispute -> freezes escrow AND single workspace owner CANNOT resolve!
        dsp = req.post(
            f"/api/workspaces/{ws_r}/marketplace/agreements/{agr_id}/dispute",
            headers=hr,
            json={"reason": "Verify edge case"},
        )
        assert dsp.status_code == 200
        disp_id = dsp.json()["disputes"][0]["dispute_id"]
        assert (
            req.post(
                f"/api/workspaces/{ws_r}/marketplace/agreements/{agr_id}/settle", headers=hr
            ).status_code
            == 409
        )
        assert (
            prov.post(
                f"/api/workspaces/{ws_p}/marketplace/disputes/{disp_id}/resolve",
                headers=hp,
                json={"resolution": "upheld_provider", "resolution_note": "Self resolve"},
            ).status_code
            == 403
        )
        assert (
            req.post(
                f"/api/workspaces/{ws_r}/marketplace/disputes/{disp_id}/resolve",
                headers=hr,
                json={"resolution": "refund_requester", "resolution_note": "Self refund"},
            ).status_code
            == 403
        )

        # Marketplace activity does NOT alter Beta LCB agent reputation!
        rep_after = {a["agent_id"]: a["reputation"] for a in prov.get("/api/agents").json()}
        assert rep_before == rep_after

        # Both workspaces reconcile cleanly!
        assert req.get(f"/api/workspaces/{ws_r}/resources/reconcile").json()["ok"] is True
        assert prov.get(f"/api/workspaces/{ws_p}/resources/reconcile").json()["ok"] is True
