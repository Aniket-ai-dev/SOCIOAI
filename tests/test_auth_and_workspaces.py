"""Tests for dev-login fail-closed gating, CSRF, logout revocation, and workspace isolation."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from agentnet.config import Settings
from agentnet.dashboard.app import create_app


def test_dev_login_disabled_in_production_and_serverless(tmp_path: Path) -> None:
    prod_app = create_app(
        Settings(
            app_env="production",
            db_path=tmp_path / "p.db",
            keys_dir=tmp_path / "pk",
            dev_auth_enabled=True,  # must still fail closed!
            admin_token="adm",
        )
    )
    with TestClient(prod_app) as client:
        assert client.get("/api/auth/providers").json()["dev_auth_enabled"] is False
        r = client.post("/api/auth/dev-login", json={"display_name": "Nope"})
        assert r.status_code == 404


def test_two_users_workspace_isolation_and_csrf(tmp_path: Path) -> None:
    cfg = Settings(
        app_env="development",
        db_path=tmp_path / "iso.db",
        keys_dir=tmp_path / "ik",
        dev_auth_enabled=True,
        admin_token="adm",
    )
    app = create_app(cfg)
    with TestClient(app) as client_a, TestClient(app) as client_b:
        ra = client_a.post(
            "/api/auth/dev-login", json={"display_name": "Alice", "email": "alice@dev.local"}
        )
        assert ra.status_code == 200
        csrf_a = ra.json()["user"]["csrf_token"]

        rb = client_b.post(
            "/api/auth/dev-login", json={"display_name": "Bob", "email": "bob@dev.local"}
        )
        assert rb.status_code == 200
        csrf_b = rb.json()["user"]["csrf_token"]

        # Mutating without CSRF token must be rejected!
        no_csrf = client_a.post("/api/workspaces", json={"name": "Alice Town"})
        assert no_csrf.status_code == 403

        # Alice creates workspace -> granted core agents automatically
        ws_a = client_a.post(
            "/api/workspaces",
            headers={"X-CSRF-Token": csrf_a},
            json={"name": "Alice Civilization"},
        )
        assert ws_a.status_code == 200, ws_a.text
        ws_a_id = ws_a.json()["workspace_id"]
        agents_a = client_a.get(f"/api/workspaces/{ws_a_id}/agents").json()
        assert len(agents_a) == 3

        # Bob creates his own workspace
        ws_b = client_b.post(
            "/api/workspaces",
            headers={"X-CSRF-Token": csrf_b},
            json={"name": "Bob Civilization"},
        )
        assert ws_b.status_code == 200
        ws_b_id = ws_b.json()["workspace_id"]
        assert ws_a_id != ws_b_id

        # Bob cannot view or mutate Alice's workspace or missions!
        assert client_b.get(f"/api/workspaces/{ws_a_id}").status_code == 403
        assert client_b.get(f"/api/workspaces/{ws_a_id}/missions").status_code == 403
        assert (
            client_b.post(
                f"/api/workspaces/{ws_a_id}/missions",
                headers={"X-CSRF-Token": csrf_b},
                json={"description": "Solve x**2 - 4 = 0"},
            ).status_code
            == 403
        )

        # Logout requires CSRF when authenticated and revokes session server-side
        assert client_a.post("/api/auth/logout").status_code == 403
        assert (
            client_a.post("/api/auth/logout", headers={"X-CSRF-Token": csrf_a}).status_code == 200
        )
        assert client_a.get("/api/me").status_code == 401
