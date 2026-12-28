"""FastAPI dependencies for per-request DB scoping, human auth, CSRF, and RBAC."""

from __future__ import annotations

import hmac
from collections.abc import Iterator
from typing import Any

from fastapi import Depends, Header, HTTPException, Request

from agentnet.auth.permissions import require_workspace_role
from agentnet.auth.sessions import AuthenticatedUser, resolve_session_user, verify_csrf
from agentnet.config import Settings
from agentnet.db import connection_scope


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_db(settings: Settings = Depends(get_settings_dep)) -> Iterator[Any]:
    """Yield a fresh isolated DB connection per HTTP request (fixes shared-conn race)."""
    with connection_scope(settings.db_path, database_url=settings.database_url) as conn:
        yield conn


def get_optional_user(
    request: Request,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> AuthenticatedUser | None:
    return resolve_session_user(conn, request, settings)


def require_user(
    user: AuthenticatedUser | None = Depends(get_optional_user),
) -> AuthenticatedUser:
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user


def require_user_csrf(
    request: Request,
    user: AuthenticatedUser = Depends(require_user),
) -> AuthenticatedUser:
    """Require valid X-CSRF-Token on mutating cookie-authenticated endpoints."""
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and not verify_csrf(request, user):
        raise HTTPException(status_code=403, detail="Missing or invalid CSRF token.")
    return user


def is_valid_admin_token(settings: Settings, authorization: str | None) -> bool:
    if not settings.admin_token or not authorization or not authorization.startswith("Bearer "):
        return False
    provided = authorization.removeprefix("Bearer ").strip()
    return bool(provided) and hmac.compare_digest(provided, settings.admin_token)


def require_admin_or_workspace_operator(
    request: Request,
    conn: Any,
    settings: Settings,
    authorization: str | None = Header(default=None),
    workspace_id: str | None = None,
    min_role: str = "admin",
) -> str:
    """Accept legacy ADMIN_TOKEN Bearer OR an authenticated human session with `min_role`."""
    if is_valid_admin_token(settings, authorization):
        return "admin"
    user = resolve_session_user(conn, request, settings)
    if user is not None:
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and not verify_csrf(request, user):
            raise HTTPException(status_code=403, detail="Missing or invalid CSRF token.")
        if workspace_id:
            require_workspace_role(conn, workspace_id, user.user_id, min_role)
            return f"user:{user.user_id}"
        # Global control/agent actions require owner/admin in at least one workspace.
        rows = conn.execute(
            "SELECT role FROM workspace_members WHERE user_id = ?", (user.user_id,)
        ).fetchall()
        from agentnet.auth.permissions import ROLE_RANK

        if any(ROLE_RANK.get(str(r["role"]), 0) >= ROLE_RANK.get(min_role, 99) for r in rows):
            return f"user:{user.user_id}"
        raise HTTPException(
            status_code=403,
            detail=f"Requires {min_role!r} role or ADMIN_TOKEN.",
        )
    if not settings.admin_token:
        raise HTTPException(
            status_code=401,
            detail="Authentication required (sign in or configure ADMIN_TOKEN).",
        )
    raise HTTPException(status_code=401, detail="Missing Bearer admin token or human session.")
