"""Tests for Phase 7 Governance, Public Directory Privacy, Inter-Civ Collab & Recovery."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.db import connect


def test_governance_proposals_directory_privacy_collab_and_recovery(tmp_path: Path) -> None:
    cfg = Settings(
        app_env="development",
        db_path=tmp_path / "gov.db",
        keys_dir=tmp_path / "gk",
        dev_auth_enabled=True,
    )
    app = create_app(cfg)
    with TestClient(app) as c1, TestClient(app) as c2:
        u1 = c1.post(
            "/api/auth/dev-login", json={"display_name": "Ada", "email": "ada.secret@dev.local"}
        ).json()["user"]
        u2 = c2.post(
            "/api/auth/dev-login", json={"display_name": "Grace", "email": "grace.secret@dev.local"}
        ).json()["user"]
        h1 = {"X-CSRF-Token": u1["csrf_token"]}
        h2 = {"X-CSRF-Token": u2["csrf_token"]}

        ws1 = c1.post("/api/workspaces", headers=h1, json={"name": "AdaPrivate"}).json()[
            "workspace_id"
        ]
        ws2 = c2.post("/api/workspaces", headers=h2, json={"name": "GracePublic"}).json()[
            "workspace_id"
        ]

        # Initialize civilizations: ws1 stays private, ws2 becomes public_directory.
        c1.get(f"/api/workspaces/{ws1}/civilization")
        c2.patch(
            f"/api/workspaces/{ws2}/civilization",
            headers=h2,
            json={"visibility": "public_directory", "motto": "Open verified science"},
        )
        # Allocate secret balance on ws2 -> must NEVER leak in public directory!
        c2.post(
            f"/api/workspaces/{ws2}/resources/allocate",
            headers=h2,
            json={
                "resource_type": "research_credits",
                "amount_units": 98765,
                "reason": "Private grant",
                "source_ref": "priv-01",
            },
        )

        # Public directory includes GracePublic only and leaks ZERO emails/balances/workspace_ids!
        directory = c1.get("/api/network/civilizations").json()
        d_json = json.dumps(directory)
        assert "GracePublic" in d_json
        assert "AdaPrivate" not in d_json
        assert "grace.secret@dev.local" not in d_json
        assert "98765" not in d_json
        assert ws2 not in d_json

        # Proposals, voting, duplicate vote rejection, and append-only triggers.
        prop = c1.post(
            f"/api/workspaces/{ws1}/governance/proposals",
            headers=h1,
            json={
                "proposal_type": "agent_conduct",
                "title": "Require SymPy for all algebra",
                "description": "Mandate deterministic verification.",
            },
        ).json()
        pid = prop["proposal_id"]
        assert (
            c1.post(
                f"/api/workspaces/{ws1}/governance/proposals/{pid}/vote",
                headers=h1,
                json={"choice": "yes", "rationale": "Safety first"},
            ).status_code
            == 200
        )
        assert (
            c1.post(
                f"/api/workspaces/{ws1}/governance/proposals/{pid}/vote",
                headers=h1,
                json={"choice": "no"},
            ).status_code
            == 409
        )
        dec = c1.post(
            f"/api/workspaces/{ws1}/governance/proposals/{pid}/finalize",
            headers=h1,
            json={"reason": "Quorum reached"},
        ).json()
        assert dec["status"] == "passed"

        conn = connect(cfg.db_path)
        try:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("UPDATE governance_votes SET choice = 'no'")
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM governance_decisions")
        finally:
            conn.close()

        # Inter-civ collaboration requires allow_inter_civ + non-private target + dual consent!
        assert (
            c1.post(
                f"/api/workspaces/{ws1}/governance/collaborations",
                headers=h1,
                json={"target_workspace_id": ws2, "scope": {"missions": True}},
            ).status_code
            == 403
        )
        c1.patch(
            f"/api/workspaces/{ws1}/governance/settings",
            headers=h1,
            json={"allow_inter_civ": True},
        )
        # Target has allow_inter_civ=False -> unsolicited invite blocked (403)!
        assert (
            c1.post(
                f"/api/workspaces/{ws1}/governance/collaborations",
                headers=h1,
                json={"target_workspace_id": ws2, "scope": {"missions": True}},
            ).status_code
            == 403
        )
        c2.patch(
            f"/api/workspaces/{ws2}/governance/settings",
            headers=h2,
            json={"allow_inter_civ": True},
        )
        collab = c1.post(
            f"/api/workspaces/{ws1}/governance/collaborations",
            headers=h1,
            json={"target_workspace_id": ws2, "scope": {"missions": True}},
        )
        assert collab.status_code == 200
        cid = collab.json()["collab_id"]
        # Initiator CANNOT self-accept!
        assert (
            c1.post(
                f"/api/workspaces/{ws1}/governance/collaborations/{cid}/decide",
                headers=h1,
                json={"decision": "accept"},
            ).status_code
            == 403
        )
        # Target accepts, then initiator revokes instantly.
        assert (
            c2.post(
                f"/api/workspaces/{ws2}/governance/collaborations/{cid}/decide",
                headers=h2,
                json={"decision": "accept"},
            ).json()["status"]
            == "active"
        )
        assert (
            c1.post(
                f"/api/workspaces/{ws1}/governance/collaborations/{cid}/decide",
                headers=h1,
                json={"decision": "revoke"},
            ).json()["status"]
            == "revoked"
        )

        # Emergency stop blocks Phase 5 allocations & upgrades; recovery checklist required!
        c1.post(f"/api/workspaces/{ws1}/emergency-stop", headers=h1)
        assert (
            c1.post(
                f"/api/workspaces/{ws1}/resources/allocate",
                headers=h1,
                json={
                    "resource_type": "materials",
                    "amount_units": 10,
                    "reason": "Blocked during stop",
                    "source_ref": "blk-1",
                },
            ).status_code
            == 423
        )
        # Incomplete checklist rejected (409) & legacy /resume blocked by checklist policy (409)!
        assert c1.post(f"/api/workspaces/{ws1}/resume", headers=h1).status_code == 409
        assert (
            c1.post(
                f"/api/workspaces/{ws1}/governance/recovery/resume",
                headers=h1,
                json={"reason": "Too early", "checklist": {"audit_reviewed": True}},
            ).status_code
            == 409
        )
        ok_rec = c1.post(
            f"/api/workspaces/{ws1}/governance/recovery/resume",
            headers=h1,
            json={
                "reason": "Verified clean state",
                "checklist": {
                    "audit_reviewed": True,
                    "no_active_threats": True,
                    "operator_acknowledged": True,
                },
            },
        )
        assert ok_rec.status_code == 200
        assert ok_rec.json()["emergency_stop"] is False
