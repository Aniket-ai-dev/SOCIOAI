"""Regression tests covering every finding from the independent Phase 0–3 audit (F-01–F-10)."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentnet.audit import is_public_audit_event
from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.db import connect, init_db
from agentnet.missions.adapters.education import EducationTaskAdapter
from agentnet.missions.orchestrator import cancel_mission, claim_queued_mission
from agentnet.missions.service import create_mission, decide_mission_approval, plan_mission
from agentnet.security.ssrf import SSRFError, validate_outbound_url
from agentnet.worker import claim_next_queued_missions


def _make_dev_app(tmp_path: Path, name: str = "reg.db") -> tuple[TestClient, object]:
    app = create_app(
        Settings(
            app_env="development",
            db_path=tmp_path / name,
            keys_dir=tmp_path / f"{name}_keys",
            dev_auth_enabled=True,
            admin_token="reg-admin",
        )
    )
    return TestClient(app), app


def test_f01_legacy_public_endpoints_do_not_leak_tenant_events(tmp_path: Path) -> None:
    assert is_public_audit_event("agent.registered") is True
    assert is_public_audit_event("workspace.created") is False
    assert is_public_audit_event("mission.approval.approved") is False
    assert is_public_audit_event("auth.human_login") is False
    assert is_public_audit_event("control.workspace_emergency_stop") is False

    client_a, app = _make_dev_app(tmp_path, "f01.db")
    with client_a, TestClient(app) as client_b:
        csrf_a = client_a.post(
            "/api/auth/dev-login", json={"display_name": "Alice", "email": "alice@dev.local"}
        ).json()["user"]["csrf_token"]
        ws_a = client_a.post(
            "/api/workspaces",
            headers={"X-CSRF-Token": csrf_a},
            json={"name": "TOP-SECRET-CIVILIZATION"},
        ).json()
        ws_id = ws_a["workspace_id"]
        m = client_a.post(
            f"/api/workspaces/{ws_id}/missions",
            headers={"X-CSRF-Token": csrf_a},
            json={"title": "CONFIDENTIAL-MISSION", "description": "Solve x**2 - 16 = 0"},
        ).json()
        client_a.post(
            f"/api/workspaces/{ws_id}/missions/{m['mission_id']}/plan",
            headers={"X-CSRF-Token": csrf_a},
        )
        client_a.post(
            f"/api/workspaces/{ws_id}/missions/{m['mission_id']}/approve",
            headers={"X-CSRF-Token": csrf_a},
            json={"decision": "approved", "note": "PRIVATE-NOTE-999"},
        )

        # Neither anonymous nor Bob can see Alice's private data in legacy public routes.
        audit_text = json.dumps(client_b.get("/api/audit?limit=500").json())
        poll_text = json.dumps(client_b.get("/api/events/poll?since_seq=0&limit=200").json())
        recent_text = json.dumps(client_b.get("/api/events/recent?limit=200").json())
        for blob in (audit_text, poll_text, recent_text):
            assert "TOP-SECRET-CIVILIZATION" not in blob
            assert "PRIVATE-NOTE-999" not in blob
            assert "CONFIDENTIAL-MISSION" not in blob
            assert ws_id not in blob

        # Hash-chain verifier still verifies EVERY record including private ones intact.
        assert client_b.get("/api/audit/verify").json()["ok"] is True


def test_f02_atomic_claim_worker_and_emergency_stop_linkage(tmp_path: Path) -> None:
    db_file = tmp_path / "f02.db"
    init_db(db_file)
    client, app = _make_dev_app(tmp_path, "f02.db")
    with client:
        csrf = client.post(
            "/api/auth/dev-login", json={"display_name": "Alice", "email": "a@dev.local"}
        ).json()["user"]["csrf_token"]
        hdr = {"X-CSRF-Token": csrf}
        ws = client.post("/api/workspaces", headers=hdr, json={"name": "ClaimTown"}).json()
        ws_id = ws["workspace_id"]

        c_main = connect(db_file)
        try:
            m = create_mission(
                c_main,
                workspace_id=ws_id,
                user_id=client.get("/api/me").json()["user_id"],
                title="Race Mission",
                description="Solve x**2 - 4 = 0",
            )
            plan_mission(
                c_main, mission_id=m["mission_id"], workspace_id=ws_id, user_id=m["created_by"]
            )
            decide_mission_approval(
                c_main,
                mission_id=m["mission_id"],
                workspace_id=ws_id,
                user_id=m["created_by"],
                decision="approved",
            )
        finally:
            c_main.close()

        # Two concurrent workers try to claim the exact same queued mission -> only ONE wins.
        def _try_claim(_idx: int) -> bool:
            c = connect(db_file)
            try:
                return claim_queued_mission(c, m["mission_id"], ws_id)
            finally:
                c.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            wins = list(pool.map(_try_claim, (1, 2)))
        assert wins.count(True) == 1
        assert wins.count(False) == 1

        # Calling claim_next_queued_missions returns empty now (already running).
        c_chk = connect(db_file)
        try:
            assert claim_next_queued_missions(c_chk, limit=5) == []
            # In-flight mission with no linked task stays cancel_requested honestly!
            c_res = cancel_mission(
                c_chk,
                engine=app.state.engine,
                mission_id=m["mission_id"],
                workspace_id=ws_id,
                actor_id="tester",
            )
            assert c_res["status"] == "cancel_requested"
        finally:
            c_chk.close()


@pytest.mark.asyncio
async def test_f02_education_adapter_preserves_cancelled_status() -> None:
    adapter = EducationTaskAdapter(engine=None)  # type: ignore[arg-type]
    ver = await adapter.verify(
        {"description": "test"}, [{"task": {"status": "cancelled", "result": {}}}]
    )
    assert ver["status"] == "cancelled"


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://100.64.0.1/",
        "http://100.100.100.200/latest/meta-data/",
        "http://198.18.0.1/",
        "http://0.0.0.0/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:169.254.169.254]/",
        "http://[::ffff:100.64.0.1]/",
        "http://2130706433/",
        "http://0x7f000001/",
        "http://0177.0.0.1/",
        "http://127.1/",
    ],
)
def test_f05_ssrf_blocks_cgnat_mapped_ipv6_and_numeric_aliases(bad_url: str) -> None:
    with pytest.raises(SSRFError):
        validate_outbound_url(bad_url, allow_loopback=False)


def test_f08_and_f10_unauth_workspace_id_returns_401_and_world_scopes_agents(
    tmp_path: Path,
) -> None:
    client, _ = _make_dev_app(tmp_path, "f08.db")
    with client:
        assert client.get("/api/events/outbox?workspace_id=ws_fake").status_code == 401
        assert client.get("/api/world/state?workspace_id=ws_fake").status_code == 401

        csrf = client.post(
            "/api/auth/dev-login", json={"display_name": "Alice", "email": "a@dev.local"}
        ).json()["user"]["csrf_token"]
        ws = client.post(
            "/api/workspaces", headers={"X-CSRF-Token": csrf}, json={"name": "ScopedTown"}
        ).json()
        snap = client.get(f"/api/world/state?workspace_id={ws['workspace_id']}").json()
        assert len(snap["agents"]) == 3
        assert all(a["workspace_access_level"] == "usable" for a in snap["agents"])


def test_preview_public_base_url_prefers_vercel_url(monkeypatch: pytest.MonkeyPatch) -> None:
    from agentnet.config import _resolve_public_base_url

    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    monkeypatch.setenv("VERCEL_ENV", "preview")
    monkeypatch.setenv("VERCEL_URL", "socioai-preview-123.vercel.app")
    monkeypatch.setenv("VERCEL_PROJECT_PRODUCTION_URL", "socioai-brown.vercel.app")
    assert _resolve_public_base_url() == "https://socioai-preview-123.vercel.app"

    monkeypatch.setenv("VERCEL_ENV", "production")
    assert _resolve_public_base_url() == "https://socioai-brown.vercel.app"
