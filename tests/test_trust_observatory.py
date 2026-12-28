"""Offline tests for Phase 4 Trust Observatory APIs, strict isolation, and live verification."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.db import connect, utc_now_iso
from agentnet.missions.service import create_mission, decide_mission_approval, plan_mission
from agentnet.reputation import (
    apply_receipt_to_reputation,
    beta_lcb,
    beta_mean,
    beta_std,
    issue_signed_receipt,
)
from agentnet.storage import InlineDatabaseArtifactStore


def _make_dev_app(tmp_path: Path, name: str = "trust.db"):
    cfg = Settings(
        app_env="development",
        db_path=tmp_path / name,
        keys_dir=tmp_path / f"{name}_keys",
        dev_auth_enabled=True,
        admin_token="trust-admin",
    )
    return create_app(cfg), cfg


def test_trust_observatory_auth_isolation_signatures_and_integrity(tmp_path: Path) -> None:
    app, cfg = _make_dev_app(tmp_path)
    with TestClient(app) as client_a, TestClient(app) as client_b, TestClient(app) as anon:
        # Alice and Bob create separate workspaces.
        ra = client_a.post(
            "/api/auth/dev-login", json={"display_name": "Alice", "email": "alice@dev.local"}
        )
        csrf_a = ra.json()["user"]["csrf_token"]
        hdr_a = {"X-CSRF-Token": csrf_a}
        ws_a = client_a.post("/api/workspaces", headers=hdr_a, json={"name": "Alice Trust Town"})
        ws_a_id = ws_a.json()["workspace_id"]

        rb = client_b.post(
            "/api/auth/dev-login", json={"display_name": "Bob", "email": "bob@dev.local"}
        )
        csrf_b = rb.json()["user"]["csrf_token"]
        hdr_b = {"X-CSRF-Token": csrf_b}
        ws_b = client_b.post("/api/workspaces", headers=hdr_b, json={"name": "Bob Trust Town"})
        ws_b_id = ws_b.json()["workspace_id"]

        # Unauthenticated -> 401; Cross-workspace -> 403.
        assert anon.get(f"/api/workspaces/{ws_a_id}/trust/overview").status_code == 401
        assert client_b.get(f"/api/workspaces/{ws_a_id}/trust/overview").status_code == 403
        assert client_b.get(f"/api/workspaces/{ws_a_id}/trust/receipts").status_code == 403
        assert client_b.get(f"/api/workspaces/{ws_a_id}/trust/audit").status_code == 403

        # Seed a real signed receipt + mission link + artifact in Alice's workspace (0 Gemini!).
        conn = connect(cfg.db_path)
        try:
            uid_a = client_a.get("/api/me").json()["user_id"]
            m_ok = create_mission(
                conn,
                workspace_id=ws_a_id,
                user_id=uid_a,
                title="Verified Math Mission",
                description="Solve x**2 - 9 = 0",
            )
            plan_mission(conn, mission_id=m_ok["mission_id"], workspace_id=ws_a_id, user_id=uid_a)
            decide_mission_approval(
                conn,
                mission_id=m_ok["mission_id"],
                workspace_id=ws_a_id,
                user_id=uid_a,
                decision="approved",
            )

            m_fail = create_mission(
                conn,
                workspace_id=ws_a_id,
                user_id=uid_a,
                title="Coding Limitation Mission",
                description="Build a Python REST API server",
                task_type="coding",
            )
            conn.execute(
                "UPDATE missions SET status = 'unable_to_verify', "
                "result_json = ? WHERE mission_id = ?",
                (
                    json.dumps(
                        {"verification": {"status": "unable_to_verify", "reasons": ["No sandbox"]}}
                    ),
                    m_fail["mission_id"],
                ),
            )
            ts = utc_now_iso()
            conn.execute(
                "INSERT INTO tasks (task_id, topic, kind, risk, status, created_at) "
                "VALUES ('tsk_obs_1', 'x**2-9=0', 'lesson', 'high', 'completed', ?)",
                (ts,),
            )
            conn.execute(
                "INSERT INTO mission_task_links (mission_id, task_id, stage_role, created_at) "
                "VALUES (?, 'tsk_obs_1', 'solver', ?)",
                (m_ok["mission_id"], ts),
            )
            conn.commit()
            rcpt = issue_signed_receipt(
                conn,
                server_private_key=app.state.engine.server_private_key,
                task_id="tsk_obs_1",
                agent_id="solver-gamma",
                role="solver",
                owner_id="vertex-math",
                partner_owner_id="aurora-edu",
                outcome="pass",
                output_sha256="a" * 64,
                verifier_details={"passed": True, "expected": ["-3", "3"]},
            )
            apply_receipt_to_reputation(
                conn,
                receipt_id=rcpt["receipt_id"],
                server_pubkey=app.state.engine.server_pubkey,
                settings=cfg,
            )
            store = InlineDatabaseArtifactStore()
            art = store.save(
                conn,
                workspace_id=ws_a_id,
                mission_id=m_ok["mission_id"],
                artifact_type="verification_report",
                title="SymPy Proof Report",
                content='{"roots":[-3,3]}',
                metadata={"verifier": "sympy"},
            )
            rid = rcpt["receipt_id"]
            aid = art["artifact_id"]
        finally:
            conn.close()

        # Overview + Agent explanation accuracy.
        ov = client_a.get(f"/api/workspaces/{ws_a_id}/trust/overview").json()
        assert ov["summary"]["agent_count"] == 3
        assert ov["summary"]["receipt_count"] == 1
        assert ov["summary"]["failed_count"] == 1
        assert ov["summary"]["audit_ok"] is True
        assert "1 workspace-scoped signed receipt" in ov["nova_explanation"]

        detail = client_a.get(f"/api/workspaces/{ws_a_id}/trust/agents/solver-gamma").json()
        expl = detail["explanation"]
        assert expl["mean"] == round(beta_mean(expl["alpha"], expl["beta"]), 4)
        assert expl["std"] == round(beta_std(expl["alpha"], expl["beta"]), 4)
        assert expl["lcb"] == round(beta_lcb(expl["alpha"], expl["beta"], cfg.lcb_z), 4)
        assert "Cosmetic XP never affects this score." in detail["nova_explanation"]

        # Compare endpoint returns granted agents only.
        cmp_rows = client_a.get(
            f"/api/workspaces/{ws_a_id}/trust/compare?agent_ids=planner-alpha,solver-gamma,ghost"
        ).json()
        assert [r["agent_id"] for r in cmp_rows] == ["planner-alpha", "solver-gamma"]

        # Strict receipt scoping: Bob CANNOT inspect or verify Alice's receipt (404).
        assert client_b.get(f"/api/workspaces/{ws_b_id}/trust/receipts").json() == []
        assert client_b.get(f"/api/workspaces/{ws_b_id}/trust/receipts/{rid}").status_code == 404
        assert (
            client_b.post(
                f"/api/workspaces/{ws_b_id}/trust/receipts/{rid}/verify", headers=hdr_b
            ).status_code
            == 404
        )

        # Valid live Ed25519 signature verification passes (CSRF enforced on POST!).
        assert (
            client_a.post(f"/api/workspaces/{ws_a_id}/trust/receipts/{rid}/verify").status_code
            == 403
        )
        ver_ok = client_a.post(
            f"/api/workspaces/{ws_a_id}/trust/receipts/{rid}/verify", headers=hdr_a
        ).json()
        assert ver_ok["signature_valid"] is True
        assert "PASSED" in ver_ok["nova_explanation"]

        # Mission evidence viewer reports SHA-256 MATCH and valid receipt signature.
        ev_ok = client_a.get(
            f"/api/workspaces/{ws_a_id}/trust/missions/{m_ok['mission_id']}/evidence"
        ).json()
        assert ev_ok["artifacts"][0]["integrity_ok"] is True
        assert ev_ok["receipts"][0]["signature_valid"] is True

        # Failures inspector captures honest unable_to_verify mission.
        fails = client_a.get(f"/api/workspaces/{ws_a_id}/trust/failures").json()
        assert fails["total_issues"] == 1
        assert fails["flagged_missions"][0]["status"] == "unable_to_verify"

        # Audit report never leaks Alice's private workspace events to Bob.
        bob_audit = json.dumps(client_b.get(f"/api/workspaces/{ws_b_id}/trust/audit").json())
        assert ws_a_id not in bob_audit
        assert "Alice Trust Town" not in bob_audit

        # Tamper receipt outcome + artifact inline_content -> detectors report FALSE honestly!
        conn = connect(cfg.db_path)
        try:
            conn.execute(
                "UPDATE task_receipts SET outcome = 'wrong_answer' WHERE receipt_id = ?", (rid,)
            )
            conn.execute(
                "UPDATE mission_artifacts SET inline_content = 'TAMPERED' WHERE artifact_id = ?",
                (aid,),
            )
            conn.commit()
        finally:
            conn.close()

        ver_bad = client_a.post(
            f"/api/workspaces/{ws_a_id}/trust/receipts/{rid}/verify", headers=hdr_a
        ).json()
        assert ver_bad["signature_valid"] is False
        assert "FAILED" in ver_bad["nova_explanation"]

        ev_bad = client_a.get(
            f"/api/workspaces/{ws_a_id}/trust/missions/{m_ok['mission_id']}/evidence"
        ).json()
        assert ev_bad["artifacts"][0]["integrity_ok"] is False
