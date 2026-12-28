"""Tests for Mission lifecycle, math/limited adapters, idempotency, stop & outbox scoping."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.missions.lifecycle import InvalidTransitionError, assert_transition


def test_mission_lifecycle_rejects_illegal_transitions() -> None:
    assert_transition("draft", "planning")
    assert_transition("awaiting_approval", "queued")
    assert_transition("running", "verifying")
    with pytest.raises(InvalidTransitionError):
        assert_transition("draft", "completed")
    with pytest.raises(InvalidTransitionError):
        assert_transition("completed", "running")


def test_mission_math_flow_honest_coding_limit_idempotency_and_outbox(tmp_path: Path) -> None:
    cfg = Settings(
        app_env="development",
        db_path=tmp_path / "msn.db",
        keys_dir=tmp_path / "mk",
        dev_auth_enabled=True,
        admin_token="adm",
    )
    app = create_app(cfg)
    with TestClient(app) as client_a, TestClient(app) as client_b:
        csrf_a = client_a.post(
            "/api/auth/dev-login", json={"display_name": "Alice", "email": "a@dev.local"}
        ).json()["user"]["csrf_token"]
        client_b.post("/api/auth/dev-login", json={"display_name": "Bob", "email": "b@dev.local"})
        hdr_a = {"X-CSRF-Token": csrf_a}

        ws_a = client_a.post("/api/workspaces", headers=hdr_a, json={"name": "Alpha"}).json()
        ws_id = ws_a["workspace_id"]

        # Create math mission with Idempotency-Key -> duplicate returns same mission_id
        m1 = client_a.post(
            f"/api/workspaces/{ws_id}/missions",
            headers={**hdr_a, "Idempotency-Key": "idem-1"},
            json={"title": "Quadratic Roots", "description": "Solve x**2 - 5*x + 6 = 0"},
        )
        assert m1.status_code == 200, m1.text
        mid = m1.json()["mission_id"]
        m_dup = client_a.post(
            f"/api/workspaces/{ws_id}/missions",
            headers={**hdr_a, "Idempotency-Key": "idem-1"},
            json={"title": "Quadratic Roots", "description": "Solve x**2 - 5*x + 6 = 0"},
        )
        assert m_dup.json()["mission_id"] == mid

        # Cannot launch before planning & approval
        assert (
            client_a.post(
                f"/api/workspaces/{ws_id}/missions/{mid}/launch", headers=hdr_a
            ).status_code
            == 409
        )

        # Plan -> Approve -> Launch -> Verified by AST-guarded SymPy!
        planned = client_a.post(
            f"/api/workspaces/{ws_id}/missions/{mid}/plan", headers=hdr_a
        ).json()
        assert planned["status"] == "awaiting_approval"
        assert planned["task_type"] == "mathematics"

        approved = client_a.post(
            f"/api/workspaces/{ws_id}/missions/{mid}/approve",
            headers=hdr_a,
            json={"decision": "approved", "note": "Looks safe"},
        ).json()
        assert approved["status"] == "queued"

        done = client_a.post(f"/api/workspaces/{ws_id}/missions/{mid}/launch", headers=hdr_a).json()
        assert done["status"] == "completed"
        assert done["result"]["verification"]["status"] == "passed"
        assert done["result"]["verification"]["details"]["expected"] == ["2", "3"]

        artifacts = client_a.get(f"/api/workspaces/{ws_id}/missions/{mid}/artifacts").json()
        assert len(artifacts) == 1
        stages = client_a.get(f"/api/workspaces/{ws_id}/missions/{mid}/stages").json()
        assert all(s["stage_status"] == "completed" for s in stages)

        # Coding mission explicitly refuses host execution -> unable_to_verify
        cm = client_a.post(
            f"/api/workspaces/{ws_id}/missions",
            headers=hdr_a,
            json={"description": "Write a python script to fetch and run tests"},
        ).json()
        cmid = cm["mission_id"]
        client_a.post(f"/api/workspaces/{ws_id}/missions/{cmid}/plan", headers=hdr_a)
        client_a.post(
            f"/api/workspaces/{ws_id}/missions/{cmid}/approve",
            headers=hdr_a,
            json={"decision": "approved"},
        )
        cdone = client_a.post(
            f"/api/workspaces/{ws_id}/missions/{cmid}/launch", headers=hdr_a
        ).json()
        assert cdone["status"] == "unable_to_verify"
        assert cdone["result"]["verification"]["status"] == "unable_to_verify"

        # Workspace emergency stop blocks new launches server-side (HTTP 423)
        stop = client_a.post(f"/api/workspaces/{ws_id}/emergency-stop", headers=hdr_a).json()
        assert stop["new_work_blocked"] is True
        xm = client_a.post(
            f"/api/workspaces/{ws_id}/missions",
            headers=hdr_a,
            json={"description": "Solve x**2 - 9 = 0"},
        ).json()
        client_a.post(f"/api/workspaces/{ws_id}/missions/{xm['mission_id']}/plan", headers=hdr_a)
        client_a.post(
            f"/api/workspaces/{ws_id}/missions/{xm['mission_id']}/approve",
            headers=hdr_a,
            json={"decision": "approved"},
        )
        blocked = client_a.post(
            f"/api/workspaces/{ws_id}/missions/{xm['mission_id']}/launch", headers=hdr_a
        )
        assert blocked.status_code == 423

        # Bob cannot read Alice's mission outbox events
        assert (
            client_b.get(f"/api/events/outbox?since_seq=0&workspace_id={ws_id}").status_code == 403
        )
        bob_global = client_b.get("/api/events/outbox?since_seq=0").json()
        assert all(e["workspace_id"] != ws_id for e in bob_global["events"])
        alice_out = client_a.get(f"/api/events/outbox?since_seq=0&workspace_id={ws_id}").json()
        assert len(alice_out["events"]) >= 5
