"""Authenticated human profile, preferences, and workspace list routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from agentnet.api.dependencies import get_db, require_user, require_user_csrf
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.db import utc_now_iso

router = APIRouter(prefix="/api/me", tags=["users"])


class UpdateProfileRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=60)
    avatar_id: str | None = Field(default=None, min_length=2, max_length=40)


class UpdatePreferencesRequest(BaseModel):
    reduced_motion: bool | None = None
    low_performance: bool | None = None
    sound_enabled: bool | None = None
    onboarding_step: str | None = Field(default=None, max_length=40)


def _load_preferences(conn: Any, user_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT reduced_motion, low_performance, sound_enabled, onboarding_step "
        "FROM user_preferences WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if not row:
        return {
            "reduced_motion": False,
            "low_performance": False,
            "sound_enabled": False,
            "onboarding_step": "welcome",
        }
    return {
        "reduced_motion": bool(row["reduced_motion"]),
        "low_performance": bool(row["low_performance"]),
        "sound_enabled": bool(row["sound_enabled"]),
        "onboarding_step": str(row["onboarding_step"]),
    }


def _list_user_workspaces(conn: Any, user_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT w.workspace_id, w.name, w.slug, w.theme_id, w.status,
               w.emergency_stop, w.created_at, m.role
        FROM workspaces w
        JOIN workspace_members m ON m.workspace_id = w.workspace_id
        WHERE m.user_id = ?
        ORDER BY w.created_at DESC
        """,
        (user_id,),
    ).fetchall()
    return [
        {
            "workspace_id": str(r["workspace_id"]),
            "name": str(r["name"]),
            "slug": str(r["slug"]),
            "theme_id": str(r["theme_id"]),
            "status": str(r["status"]),
            "emergency_stop": bool(r["emergency_stop"]),
            "role": str(r["role"]),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]


@router.get("")
async def get_me(
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    return {
        **user.to_public_dict(),
        "preferences": _load_preferences(conn, user.user_id),
        "workspaces": _list_user_workspaces(conn, user.user_id),
    }


@router.patch("")
async def patch_me(
    body: UpdateProfileRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    new_name = body.display_name.strip() if body.display_name else user.display_name
    new_avatar = body.avatar_id.strip() if body.avatar_id else user.avatar_id
    conn.execute(
        "UPDATE users SET display_name = ?, avatar_id = ?, updated_at = ? WHERE user_id = ?",
        (new_name, new_avatar, utc_now_iso(), user.user_id),
    )
    conn.commit()
    return {
        **user.to_public_dict(),
        "display_name": new_name,
        "avatar_id": new_avatar,
    }


@router.get("/workspaces")
async def get_my_workspaces(
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    return _list_user_workspaces(conn, user.user_id)


@router.get("/preferences")
async def get_my_preferences(
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    return _load_preferences(conn, user.user_id)


@router.patch("/preferences")
async def patch_my_preferences(
    body: UpdatePreferencesRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    current = _load_preferences(conn, user.user_id)
    updated = {
        "reduced_motion": (
            body.reduced_motion if body.reduced_motion is not None else current["reduced_motion"]
        ),
        "low_performance": (
            body.low_performance if body.low_performance is not None else current["low_performance"]
        ),
        "sound_enabled": (
            body.sound_enabled if body.sound_enabled is not None else current["sound_enabled"]
        ),
        "onboarding_step": (
            body.onboarding_step.strip()
            if body.onboarding_step is not None
            else current["onboarding_step"]
        ),
    }
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO user_preferences
            (user_id, reduced_motion, low_performance, sound_enabled, onboarding_step, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            reduced_motion = excluded.reduced_motion,
            low_performance = excluded.low_performance,
            sound_enabled = excluded.sound_enabled,
            onboarding_step = excluded.onboarding_step,
            updated_at = excluded.updated_at
        """,
        (
            user.user_id,
            int(updated["reduced_motion"]),
            int(updated["low_performance"]),
            int(updated["sound_enabled"]),
            updated["onboarding_step"],
            ts,
        ),
    )
    conn.commit()
    return updated
