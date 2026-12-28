"""Human authentication router: Firebase Admin SDK session exchange, logout, and dev-only auth."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from agentnet.api.dependencies import get_db, get_optional_user, get_settings_dep, require_user_csrf
from agentnet.audit import append_event
from agentnet.auth.firebase import (
    FirebaseAuthError,
    is_firebase_configured,
    revoke_firebase_user_tokens,
    verify_firebase_token,
)
from agentnet.auth.sessions import (
    AccountDisabledError,
    AuthenticatedUser,
    clear_session_cookie,
    create_session,
    list_user_linked_methods,
    record_user_identity,
    revoke_all_user_sessions,
    revoke_session,
    revoke_session_by_cookie,
    set_session_cookie,
    upsert_human_user,
    verify_csrf,
)
from agentnet.config import Settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class FirebaseSessionRequest(BaseModel):
    id_token: str = Field(min_length=20, max_length=16384)


class DevLoginRequest(BaseModel):
    display_name: str = Field(min_length=2, max_length=60)
    email: str = Field(default="dev@local.socioai", max_length=120)
    avatar_id: str = Field(default="mayor_teal", max_length=40)


def _assert_same_origin(request: Request, settings: Settings) -> None:
    """Block cross-site login-CSRF attempts on cookie-minting JSON endpoints."""
    sec_fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
    if sec_fetch_site == "cross-site":
        raise HTTPException(status_code=403, detail="Cross-site authentication request rejected.")

    origin = request.headers.get("origin", "").strip()
    if not origin:
        return
    parsed_origin = urlparse(origin)
    origin_host = (parsed_origin.netloc or "").lower()
    if not origin_host:
        raise HTTPException(status_code=403, detail="Invalid Origin header.")

    allowed_hosts: set[str] = set()
    req_host = (
        request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    ).lower()
    if req_host:
        allowed_hosts.add(req_host.split(",", 1)[0].strip())
    for url in (settings.public_base_url, settings.public_app_url):
        if url:
            host = (urlparse(url).netloc or "").lower()
            if host:
                allowed_hosts.add(host)
    if settings.app_env == "development":
        allowed_hosts.update(
            {"127.0.0.1:5173", "localhost:5173", "127.0.0.1:8000", "localhost:8000"}
        )

    if origin_host not in allowed_hosts:
        raise HTTPException(status_code=403, detail="Authentication Origin mismatch.")


@router.get("/providers")
async def auth_providers(settings: Settings = Depends(get_settings_dep)) -> dict[str, Any]:
    fb_ok = is_firebase_configured(settings)
    dev_ok = bool(
        settings.dev_auth_enabled
        and settings.app_env == "development"
        and not settings.is_serverless
    )
    return {
        "app_env": settings.app_env,
        "auth_mode": "firebase" if fb_ok else ("dev_local" if dev_ok else "token_only"),
        "firebase_configured": fb_ok,
        "firebase_project_id": settings.firebase_project_id or None,
        "require_email_verified": settings.firebase_require_email_verified,
        # Explicitly report false in staging/production/serverless.
        "dev_auth_enabled": dev_ok,
    }


@router.post("/session")
async def create_firebase_session(
    body: FirebaseSessionRequest,
    request: Request,
    response: Response,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    """Verify a Firebase ID token via Admin SDK and mint a revocable SocioAI session cookie."""
    _assert_same_origin(request, settings)
    try:
        identity = verify_firebase_token(
            body.id_token,
            settings=settings,
            check_revoked=True,
        )
    except FirebaseAuthError as exc:
        append_event(
            conn,
            "auth.firebase_rejected",
            "anonymous",
            {"code": exc.code, "status": exc.status_code},
        )
        conn.commit()
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "code": exc.code},
        )

    try:
        user = upsert_human_user(
            conn,
            identity_provider=identity.provider,
            provider_subject=identity.subject,
            email=identity.email,
            display_name=identity.display_name,
            email_verified=identity.email_verified,
            sign_in_method=identity.sign_in_method,
        )
    except AccountDisabledError as exc:
        append_event(
            conn,
            "auth.firebase_rejected",
            "anonymous",
            {"code": "account_disabled", "status": 403},
        )
        conn.commit()
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    # Session fixation protection: revoke any pre-existing cookie before rotating.
    revoke_session_by_cookie(conn, request, settings)
    raw_token, _session_id, csrf_token = create_session(conn, user["user_id"], settings)
    append_event(
        conn,
        "auth.human_login",
        f"user:{user['user_id']}",
        {
            "provider": identity.provider,
            "sign_in_method": identity.sign_in_method,
            "email_verified": identity.email_verified,
        },
    )
    if user.get("newly_linked"):
        append_event(
            conn,
            "auth.account_linked",
            f"user:{user['user_id']}",
            {"provider": identity.provider, "sign_in_method": identity.sign_in_method},
        )
    conn.commit()

    payload = {
        "user": {
            "user_id": user["user_id"],
            "identity_provider": user["identity_provider"],
            "email": user["email"],
            "email_verified": user["email_verified"],
            "display_name": user["display_name"],
            "avatar_id": user["avatar_id"],
            "linked_methods": user["linked_methods"],
            "csrf_token": csrf_token,
        }
    }
    resp = JSONResponse(status_code=200, content=payload)
    set_session_cookie(resp, raw_token, settings)
    return resp


@router.post("/link")
async def record_linked_provider(
    body: FirebaseSessionRequest,
    request: Request,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    """Record a newly linked Firebase sign-in method strictly for the SAME Firebase UID."""
    _assert_same_origin(request, settings)
    if user.identity_provider != "firebase":
        raise HTTPException(
            status_code=400,
            detail="Account linking is only available for Firebase-authenticated accounts.",
        )
    try:
        identity = verify_firebase_token(
            body.id_token,
            settings=settings,
            check_revoked=True,
        )
    except FirebaseAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    if identity.subject != user.provider_subject:
        append_event(
            conn,
            "auth.link_rejected",
            f"user:{user.user_id}",
            {"reason": "uid_mismatch"},
        )
        conn.commit()
        raise HTTPException(
            status_code=403,
            detail="Cannot link a different Firebase account UID to this session.",
        )

    newly_linked = record_user_identity(
        conn,
        provider=identity.provider,
        provider_subject=identity.subject,
        user_id=user.user_id,
        sign_in_method=identity.sign_in_method,
        email_verified=identity.email_verified,
    )
    if newly_linked:
        append_event(
            conn,
            "auth.account_linked",
            f"user:{user.user_id}",
            {"provider": identity.provider, "sign_in_method": identity.sign_in_method},
        )
        conn.commit()
    return {
        "ok": True,
        "linked_methods": list_user_linked_methods(conn, user.user_id),
    }


@router.post("/dev-login")
async def dev_login(
    body: DevLoginRequest,
    response: Response,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    """Strictly development-only sign-in. Always returns 404 in staging/production/serverless."""
    if not settings.dev_auth_enabled or settings.app_env != "development" or settings.is_serverless:
        raise HTTPException(status_code=404, detail="Not found.")

    subject = f"dev:{body.email.strip().lower()}"
    user = upsert_human_user(
        conn,
        identity_provider="dev_local",
        provider_subject=subject,
        email=body.email.strip().lower(),
        display_name=body.display_name.strip(),
        avatar_id=body.avatar_id.strip() or "mayor_teal",
        email_verified=True,
        sign_in_method="dev_local",
    )
    raw_token, _session_id, csrf_token = create_session(conn, user["user_id"], settings)
    set_session_cookie(response, raw_token, settings)
    append_event(
        conn,
        "auth.dev_login",
        f"user:{user['user_id']}",
        {"note": "Local development login only"},
    )
    conn.commit()
    return {
        "user": {
            "user_id": user["user_id"],
            "identity_provider": user["identity_provider"],
            "email": user["email"],
            "email_verified": user["email_verified"],
            "display_name": user["display_name"],
            "avatar_id": user["avatar_id"],
            "linked_methods": user["linked_methods"],
            "csrf_token": csrf_token,
        }
    }


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser | None = Depends(get_optional_user),
) -> dict[str, bool]:
    if user is not None:
        if not verify_csrf(request, user):
            raise HTTPException(status_code=403, detail="Missing or invalid CSRF token.")
        revoke_session(conn, user.session_id)
        append_event(conn, "auth.logout", f"user:{user.user_id}", {"session_id": user.session_id})
        conn.commit()
    clear_session_cookie(response, settings)
    return {"ok": True}


@router.post("/logout-all")
async def logout_all(
    response: Response,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    """Revoke every active SocioAI session and Firebase refresh tokens for the current user."""
    revoked_count = revoke_all_user_sessions(conn, user.user_id)
    fb_revoked = False
    if user.identity_provider == "firebase":
        fb_revoked = revoke_firebase_user_tokens(user.provider_subject, settings=settings)
    append_event(
        conn,
        "auth.logout_all",
        f"user:{user.user_id}",
        {"revoked_sessions": revoked_count, "firebase_tokens_revoked": fb_revoked},
    )
    conn.commit()
    clear_session_cookie(response, settings)
    return {
        "ok": True,
        "revoked_sessions": revoked_count,
        "firebase_tokens_revoked": fb_revoked,
    }
