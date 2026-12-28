"""Mocked CI tests for Firebase Admin SDK auth, session lifecycle, CSRF & isolation.

Zero real Firebase credentials or network calls are required.
"""

from __future__ import annotations

import json
import time
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from firebase_admin import auth as fb_auth

from agentnet.audit import is_public_audit_event
from agentnet.auth import firebase as fb_mod
from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.db import connect, utc_now, utc_now_iso
from agentnet.migrations import MIGRATIONS, applied_versions

FAKE_SA_JSON = json.dumps(
    {
        "type": "service_account",
        "project_id": "socioai-test",
        "private_key": "-----BEGIN PRIVATE KEY-----\nTEST\n-----END PRIVATE KEY-----\n",
        "client_email": "firebase-adminsdk@socioai-test.iam.gserviceaccount.com",
    }
)

FAKE_JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ0ZXN0In0.sig"


def _fb_settings(tmp_path: Path, *, name: str = "fb.db", **overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "app_env": "staging",
        "db_path": tmp_path / name,
        "keys_dir": tmp_path / f"{name}_keys",
        "firebase_project_id": "socioai-test",
        "firebase_service_account_json": FAKE_SA_JSON,
        "firebase_require_email_verified": True,
        "firebase_max_auth_age_seconds": 300,
        "public_base_url": "https://staging.socioai.test",
        "public_app_url": "https://staging.socioai.test",
        "admin_token": "fb-test-admin",
    }
    base.update(overrides)
    return Settings(**base)


def _claims(
    uid: str = "uid-alice",
    *,
    email: str = "alice@example.com",
    email_verified: bool = True,
    sign_in_provider: str = "google.com",
    project_id: str = "socioai-test",
    name: str = "Alice",
    now: int | None = None,
    auth_age: int = 10,
    exp_offset: int = 3600,
) -> dict[str, Any]:
    ts = int(time.time()) if now is None else now
    return {
        "iss": f"https://securetoken.google.com/{project_id}",
        "aud": project_id,
        "sub": uid,
        "uid": uid,
        "email": email,
        "email_verified": email_verified,
        "name": name,
        "iat": ts - 10,
        "exp": ts + exp_offset,
        "auth_time": ts - auth_age,
        "firebase": {"sign_in_provider": sign_in_provider},
    }


@pytest.fixture
def _stub_firebase_app(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    fake_app = MagicMock(name="FakeFirebaseApp")
    monkeypatch.setattr(fb_mod, "get_firebase_app", lambda settings: fake_app)
    return fake_app


def test_providers_and_fail_closed_when_unconfigured(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            app_env="staging",
            db_path=tmp_path / "nocfg.db",
            keys_dir=tmp_path / "nk",
            firebase_project_id="",
            firebase_service_account_json="",
            dev_auth_enabled=True,
        )
    )
    with TestClient(app) as client:
        prov = client.get("/api/auth/providers").json()
        assert prov["firebase_configured"] is False
        assert prov["dev_auth_enabled"] is False
        assert prov["auth_mode"] == "token_only"
        assert client.post("/api/auth/dev-login", json={"display_name": "Nope"}).status_code == 404
        assert client.get("/api/health").json()["auth_mode"] == "token_only"
        assert client.post("/api/auth/session", json={"id_token": FAKE_JWT}).status_code == 503


def test_firebase_session_cookie_flags_csrf_rotation_and_audit_privacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _stub_firebase_app: MagicMock
) -> None:
    assert is_public_audit_event("auth.human_login") is False
    assert is_public_audit_event("auth.logout_all") is False
    assert is_public_audit_event("auth.firebase_rejected") is False
    assert is_public_audit_event("auth.account_linked") is False

    monkeypatch.setattr(fb_auth, "verify_id_token", lambda *a, **kw: _claims())
    revoke_mock = MagicMock()
    monkeypatch.setattr(fb_auth, "revoke_refresh_tokens", revoke_mock)

    cfg = _fb_settings(tmp_path)
    app = create_app(cfg)
    with TestClient(app, base_url="https://staging.socioai.test") as client:
        assert client.get("/api/auth/providers").json()["firebase_configured"] is True
        assert client.get("/api/health").json()["auth_mode"] == "firebase"

        # Cross-origin login-CSRF must be rejected!
        bad_origin = client.post(
            "/api/auth/session",
            headers={"Origin": "https://evil.example"},
            json={"id_token": FAKE_JWT},
        )
        assert bad_origin.status_code == 403
        bad_fetch = client.post(
            "/api/auth/session",
            headers={"Sec-Fetch-Site": "cross-site"},
            json={"id_token": FAKE_JWT},
        )
        assert bad_fetch.status_code == 403

        # Valid login mints HttpOnly, Secure, SameSite=Lax cookie.
        r1 = client.post(
            "/api/auth/session",
            headers={"Origin": "https://staging.socioai.test"},
            json={"id_token": FAKE_JWT},
        )
        assert r1.status_code == 200, r1.text
        set_cookie = r1.headers["set-cookie"].lower()
        assert "httponly" in set_cookie
        assert "secure" in set_cookie
        assert "samesite=lax" in set_cookie
        first_token = client.cookies.get(cfg.session_cookie_name)
        csrf1 = r1.json()["user"]["csrf_token"]
        assert r1.json()["user"]["email_verified"] is True
        assert r1.json()["user"]["linked_methods"] == ["google.com"]

        # Re-login rotates session (fixation defense: prior cookie is revoked!).
        r2 = client.post("/api/auth/session", json={"id_token": FAKE_JWT})
        assert r2.status_code == 200
        second_token = client.cookies.get(cfg.session_cookie_name)
        csrf2 = r2.json()["user"]["csrf_token"]
        assert second_token != first_token
        with TestClient(app, base_url="https://staging.socioai.test") as old_client:
            old_client.cookies.set(cfg.session_cookie_name, str(first_token))
            assert old_client.get("/api/me").status_code == 401

        # Confirm only SHA-256 hashes exist in user_sessions (never raw tokens!).
        conn = connect(cfg.db_path)
        try:
            assert applied_versions(conn) == {m.version for m in MIGRATIONS}
            hashes = [
                str(r["token_hash"])
                for r in conn.execute("SELECT token_hash FROM user_sessions").fetchall()
            ]
            assert all(h not in (first_token, second_token) and len(h) == 64 for h in hashes)
        finally:
            conn.close()

        # Logout requires CSRF token when authenticated.
        assert client.post("/api/auth/logout").status_code == 403
        # Logout-all revokes all DB sessions AND calls Firebase revoke_refresh_tokens.
        la = client.post("/api/auth/logout-all", headers={"X-CSRF-Token": csrf2})
        assert la.status_code == 200
        assert la.json()["revoked_sessions"] >= 1
        assert la.json()["firebase_tokens_revoked"] is True
        revoke_mock.assert_called_once()
        assert revoke_mock.call_args[0][0] == "uid-alice"
        with TestClient(app, base_url="https://staging.socioai.test") as revoked_client:
            revoked_client.cookies.set(cfg.session_cookie_name, str(second_token))
            assert revoked_client.get("/api/me").status_code == 401
        # Ensure auth.* events never leak in public audit polling.
        assert "auth." not in json.dumps(client.get("/api/audit?limit=200").json())
        assert csrf1 != csrf2


@pytest.mark.parametrize(
    "side_effect,expected_status,expected_code",
    [
        (fb_auth.ExpiredIdTokenError("expired", None), 401, "token_expired"),
        (fb_auth.RevokedIdTokenError("revoked"), 401, "token_revoked"),
        (fb_auth.InvalidIdTokenError("bad"), 401, "invalid_token"),
        (fb_auth.UserDisabledError("disabled"), 403, "user_disabled"),
        (fb_auth.CertificateFetchError("net", None), 503, "verifier_unavailable"),
    ],
)
def test_firebase_error_mapping(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    _stub_firebase_app: MagicMock,
    side_effect: Exception,
    expected_status: int,
    expected_code: str,
) -> None:
    def _boom(*_a: Any, **_kw: Any) -> dict[str, Any]:
        raise side_effect

    monkeypatch.setattr(fb_auth, "verify_id_token", _boom)
    app = create_app(_fb_settings(tmp_path, name=f"err_{expected_code}.db"))
    with TestClient(app) as client:
        r = client.post("/api/auth/session", json={"id_token": FAKE_JWT})
        assert r.status_code == expected_status
        assert r.json()["code"] == expected_code


def test_firebase_claim_guards_and_unverified_email_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _stub_firebase_app: MagicMock
) -> None:
    app = create_app(_fb_settings(tmp_path, name="claims.db"))
    with TestClient(app) as client:
        # Wrong project audience
        monkeypatch.setattr(
            fb_auth, "verify_id_token", lambda *a, **kw: _claims(project_id="other-proj")
        )
        r_aud = client.post("/api/auth/session", json={"id_token": FAKE_JWT})
        assert r_aud.status_code == 401

        # Stale auth_time (> 300s)
        monkeypatch.setattr(fb_auth, "verify_id_token", lambda *a, **kw: _claims(auth_age=600))
        r_stale = client.post("/api/auth/session", json={"id_token": FAKE_JWT})
        assert r_stale.status_code == 401
        assert r_stale.json()["code"] == "stale_auth_time"

        # Unverified Email/Password account blocked with email_not_verified
        monkeypatch.setattr(
            fb_auth,
            "verify_id_token",
            lambda *a, **kw: _claims(email_verified=False, sign_in_provider="password"),
        )
        r_unv = client.post("/api/auth/session", json={"id_token": FAKE_JWT})
        assert r_unv.status_code == 403
        assert r_unv.json()["code"] == "email_not_verified"

        # Same user verifies email -> succeeds!
        monkeypatch.setattr(
            fb_auth,
            "verify_id_token",
            lambda *a, **kw: _claims(email_verified=True, sign_in_provider="password"),
        )
        r_ok = client.post("/api/auth/session", json={"id_token": FAKE_JWT})
        assert r_ok.status_code == 200
        assert r_ok.json()["user"]["email"] == "alice@example.com"


def test_account_linking_non_merge_and_two_user_workspace_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _stub_firebase_app: MagicMock
) -> None:
    cfg = _fb_settings(tmp_path, name="iso.db", firebase_require_email_verified=False)
    app = create_app(cfg)
    with (
        TestClient(app, base_url="https://staging.socioai.test") as client_a,
        TestClient(app, base_url="https://staging.socioai.test") as client_b,
    ):
        # User A registers via unverified password -> email NOT trusted/stored.
        monkeypatch.setattr(
            fb_auth,
            "verify_id_token",
            lambda *a, **kw: _claims(
                "uid-a",
                email="shared@example.com",
                email_verified=False,
                sign_in_provider="password",
            ),
        )
        ra = client_a.post("/api/auth/session", json={"id_token": FAKE_JWT})
        assert ra.status_code == 200
        assert ra.json()["user"]["email"] is None
        csrf_a = ra.json()["user"]["csrf_token"]
        uid_a = ra.json()["user"]["user_id"]

        # User B signs in with DIFFERENT Firebase UID and same email -> NEVER auto-merged!
        monkeypatch.setattr(
            fb_auth,
            "verify_id_token",
            lambda *a, **kw: _claims(
                "uid-b",
                email="shared@example.com",
                email_verified=True,
                sign_in_provider="google.com",
                name="Bob",
            ),
        )
        rb = client_b.post("/api/auth/session", json={"id_token": FAKE_JWT})
        assert rb.status_code == 200
        assert rb.json()["user"]["user_id"] != uid_a
        csrf_b = rb.json()["user"]["csrf_token"]

        # Safe link endpoint rejects mismatched UID (403) and accepts same UID (200).
        bad_link = client_a.post(
            "/api/auth/link",
            headers={"X-CSRF-Token": csrf_a},
            json={"id_token": FAKE_JWT},
        )
        assert bad_link.status_code == 403
        monkeypatch.setattr(
            fb_auth,
            "verify_id_token",
            lambda *a, **kw: _claims(
                "uid-a",
                email="shared@example.com",
                email_verified=True,
                sign_in_provider="google.com",
            ),
        )
        good_link = client_a.post(
            "/api/auth/link",
            headers={"X-CSRF-Token": csrf_a},
            json={"id_token": FAKE_JWT},
        )
        assert good_link.status_code == 200
        assert set(good_link.json()["linked_methods"]) == {"password", "google.com"}

        # Cross-workspace isolation and unauthenticated 401 checks.
        ws_a = client_a.post(
            "/api/workspaces",
            headers={"X-CSRF-Token": csrf_a},
            json={"name": "Alice Firebase Town"},
        )
        assert ws_a.status_code == 200
        ws_a_id = ws_a.json()["workspace_id"]
        assert client_b.get(f"/api/workspaces/{ws_a_id}").status_code == 403
        assert client_b.get(f"/api/workspaces/{ws_a_id}/missions").status_code == 403
        assert (
            client_b.post(
                f"/api/workspaces/{ws_a_id}/missions",
                headers={"X-CSRF-Token": csrf_b},
                json={"description": "Solve x**2 - 1 = 0"},
            ).status_code
            == 403
        )
        assert client_b.get(f"/api/events/outbox?workspace_id={ws_a_id}").status_code == 403

        # Session expiry enforcement.
        conn = connect(cfg.db_path)
        try:
            past = utc_now_iso(utc_now() - timedelta(hours=2))
            conn.execute("UPDATE user_sessions SET expires_at = ? WHERE user_id = ?", (past, uid_a))
            conn.commit()
        finally:
            conn.close()
        assert client_a.get("/api/me").status_code == 401
