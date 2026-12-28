"""Tests for Phase 6 Workforce: matching, DAG cycles, mock provider, lease recovery, outbox."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.db import connect
from agentnet.events.outbox import process_outbox_deliveries
from agentnet.missions.mock_provider import make_mock_invoker
from agentnet.missions.orchestrator import execute_mission
from agentnet.missions.service import create_mission, decide_mission_approval, plan_mission


@pytest.mark.asyncio
async def test_workforce_dag_mock_execution_truthful_failure_and_recovery(tmp_path: Path) -> None:
    cfg = Settings(
        app_env="development",
        db_path=tmp_path / "wf.db",
        keys_dir=tmp_path / "wk",
        dev_auth_enabled=True,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        user = client.post(
            "/api/auth/dev-login", json={"display_name": "Ops", "email": "ops@dev.local"}
        ).json()["user"]
        hdr = {"X-CSRF-Token": user["csrf_token"]}
        ws_id = client.post("/api/workspaces", headers=hdr, json={"name": "WorkforceTown"}).json()[
            "workspace_id"
        ]

        # Capability matching returns Solver-Gamma eligible for math_solving.
        matched = client.post(
            f"/api/workspaces/{ws_id}/workforce/match",
            headers=hdr,
            json={"required_capabilities": ["math_solving"]},
        ).json()
        assert any(m["agent_id"] == "solver-gamma" and m["eligible"] for m in matched)

        # Create + plan an education mission and test DAG cycle rejection!
        m = client.post(
            f"/api/workspaces/{ws_id}/missions",
            headers=hdr,
            json={
                "title": "Mock Verified Lesson",
                "description": "Class 10 quadratic lesson: factoring x**2 - 5*x + 6 = 0",
                "task_type": "education",
            },
        ).json()
        mid = m["mission_id"]
        client.post(f"/api/workspaces/{ws_id}/missions/{mid}/plan", headers=hdr)

        cyc = client.put(
            f"/api/workspaces/{ws_id}/missions/{mid}/dependencies",
            headers=hdr,
            json={
                "edges": [
                    {"stage_name": "plan", "depends_on_stage": "write"},
                    {"stage_name": "write", "depends_on_stage": "plan"},
                ]
            },
        )
        assert cyc.status_code == 422

        valid_dag = client.put(
            f"/api/workspaces/{ws_id}/missions/{mid}/dependencies",
            headers=hdr,
            json={
                "edges": [
                    {"stage_name": "write", "depends_on_stage": "plan"},
                    {"stage_name": "solve", "depends_on_stage": "write"},
                    {"stage_name": "verify", "depends_on_stage": "solve"},
                ]
            },
        )
        assert valid_dag.status_code == 200

        # Assign agent to stage.
        asg = client.post(
            f"/api/workspaces/{ws_id}/missions/{mid}/assign",
            headers=hdr,
            json={"stage_name": "solve", "agent_id": "solver-gamma", "role": "solver"},
        )
        assert asg.status_code == 200

        # Approve & run with explicit deterministic_mock provider (ZERO Gemini calls!).
        client.post(
            f"/api/workspaces/{ws_id}/missions/{mid}/approve",
            headers=hdr,
            json={"decision": "approved"},
        )
        conn = connect(cfg.db_path)
        try:
            res = await execute_mission(
                conn,
                engine=app.state.engine,
                invoker=make_mock_invoker("valid"),
                mission_id=mid,
                workspace_id=ws_id,
                actor_id="test",
                provider_mode="deterministic_mock",
            )
            assert res["status"] == "completed"
            assert res["result"]["provider_mode"] == "deterministic_mock"

            # Wrong answer from mock solver MUST fail verification (no forged completion!).
            m_bad = create_mission(
                conn,
                workspace_id=ws_id,
                user_id=user["user_id"],
                title="Bad Solver Lesson",
                description="Class 10 quadratic lesson factoring",
                task_type="education",
            )
            plan_mission(
                conn, mission_id=m_bad["mission_id"], workspace_id=ws_id, user_id=user["user_id"]
            )
            decide_mission_approval(
                conn,
                mission_id=m_bad["mission_id"],
                workspace_id=ws_id,
                user_id=user["user_id"],
                decision="approved",
            )
            bad_res = await execute_mission(
                conn,
                engine=app.state.engine,
                invoker=make_mock_invoker("wrong_answer"),
                mission_id=m_bad["mission_id"],
                workspace_id=ws_id,
                actor_id="test",
                provider_mode="deterministic_mock",
            )
            assert bad_res["status"] == "failed"

            # Outbox durable delivery retry + dead-lettering test!
            def _always_fail(_evt):
                raise RuntimeError("consumer offline")

            s1 = process_outbox_deliveries(
                conn,
                consumer_name="failing_sink",
                handler=_always_fail,
                workspace_id=ws_id,
                max_attempts=2,
            )
            assert s1["retried"] >= 1
            conn.execute(
                "UPDATE outbox_deliveries SET next_retry_at = '2000-01-01T00:00:00+00:00' "
                "WHERE consumer_name = 'failing_sink'"
            )
            conn.commit()
            s2 = process_outbox_deliveries(
                conn,
                consumer_name="failing_sink",
                handler=_always_fail,
                workspace_id=ws_id,
                max_attempts=2,
            )
            assert s2["dead_letter"] >= 1

            # Expired lease recovery requeues stale running mission!
            m_stale = create_mission(
                conn,
                workspace_id=ws_id,
                user_id=user["user_id"],
                title="Stale Worker Mission",
                description="Solve x**2 - 1 = 0",
            )
            conn.execute(
                "UPDATE missions SET status = 'running', claimed_by = 'dead-worker', "
                "lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE mission_id = ?",
                (m_stale["mission_id"],),
            )
            conn.commit()
        finally:
            conn.close()

        rec = client.post(f"/api/workspaces/{ws_id}/workforce/recover", headers=hdr).json()
        assert m_stale["mission_id"] in rec["requeued"]

        perf = client.get(f"/api/workspaces/{ws_id}/workforce/performance").json()
        gamma = next(p for p in perf if p["agent_id"] == "solver-gamma")
        assert gamma["workspace_verified_passes"] >= 1
        assert gamma["workspace_verified_failures"] >= 1
        assert gamma["evidence_source"] == "signed_task_receipts_only"
