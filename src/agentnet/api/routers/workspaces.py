"""Workspace creation, RBAC membership, agent access grants, and workspace controls."""

from __future__ import annotations

import json
import re
import secrets
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from agentnet.api.dependencies import (
    get_db,
    get_settings_dep,
    require_user,
    require_user_csrf,
)
from agentnet.audit import append_event
from agentnet.auth.permissions import ensure_default_agent_grants, require_workspace_role
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.config import Settings
from agentnet.db import DbIntegrityError, utc_now_iso
from agentnet.events.outbox import emit_outbox_event
from agentnet.registry import get_agent_profile

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


class CreateWorkspaceRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    slug: str | None = Field(default=None, max_length=60)
    theme_id: str = Field(default="starter_village", max_length=40)


class UpdateWorkspaceRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    theme_id: str | None = Field(default=None, max_length=40)
    onboarding: dict[str, Any] | None = None


class AddMemberRequest(BaseModel):
    user_id: str = Field(min_length=3, max_length=64)
    role: Literal["admin", "operator", "viewer"] = "operator"


class UpdateMemberRequest(BaseModel):
    role: Literal["owner", "admin", "operator", "viewer"]


class GrantAgentRequest(BaseModel):
    agent_id: str = Field(min_length=2, max_length=64)
    access_level: Literal["visible", "usable", "admin"] = "usable"


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "town"
    return f"{base}-{secrets.token_hex(2)}"


def _workspace_dict(row: Any, role: str) -> dict[str, Any]:
    return {
        "workspace_id": str(row["workspace_id"]),
        "name": str(row["name"]),
        "slug": str(row["slug"]),
        "created_by": str(row["created_by"]),
        "theme_id": str(row["theme_id"]),
        "status": str(row["status"]),
        "emergency_stop": bool(row["emergency_stop"]),
        "onboarding": json.loads(row["onboarding_json"] or "{}"),
        "role": role,
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


@router.post("")
async def create_workspace(
    body: CreateWorkspaceRequest,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    ws_id = f"ws_{secrets.token_hex(6)}"
    slug = (
        re.sub(r"[^a-z0-9-]+", "-", body.slug.lower()).strip("-")[:50]
        if body.slug
        else _slugify(body.name)
    )
    ts = utc_now_iso()
    try:
        conn.execute(
            """
            INSERT INTO workspaces (
                workspace_id, name, slug, created_by, theme_id, status,
                emergency_stop, onboarding_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'active', 0, '{}', ?, ?)
            """,
            (ws_id, body.name.strip(), slug, user.user_id, body.theme_id.strip(), ts, ts),
        )
    except DbIntegrityError as exc:
        raise HTTPException(
            status_code=409, detail=f"Workspace slug {slug!r} already exists."
        ) from exc

    conn.execute(
        """
        INSERT INTO workspace_members (workspace_id, user_id, role, created_at)
        VALUES (?, ?, 'owner', ?)
        """,
        (ws_id, user.user_id, ts),
    )
    ensure_default_agent_grants(conn, ws_id, user.user_id)
    append_event(
        conn,
        "workspace.created",
        f"user:{user.user_id}",
        {"workspace_id": ws_id, "name": body.name.strip(), "slug": slug},
        created_at=ts,
    )
    conn.commit()
    emit_outbox_event(
        conn,
        event_type="workspace.created",
        actor_id=f"user:{user.user_id}",
        workspace_id=ws_id,
        data={"name": body.name.strip(), "slug": slug},
        bus=request.app.state.bus,
    )
    row = conn.execute("SELECT * FROM workspaces WHERE workspace_id = ?", (ws_id,)).fetchone()
    return _workspace_dict(row, "owner")


@router.get("")
async def list_workspaces(
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT w.*, m.role
        FROM workspaces w
        JOIN workspace_members m ON m.workspace_id = w.workspace_id
        WHERE m.user_id = ?
        ORDER BY w.created_at DESC
        """,
        (user.user_id,),
    ).fetchall()
    return [_workspace_dict(r, str(r["role"])) for r in rows]


@router.get("/{workspace_id}")
async def get_workspace(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    role = require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    row = conn.execute(
        "SELECT * FROM workspaces WHERE workspace_id = ?", (workspace_id,)
    ).fetchone()
    return _workspace_dict(row, role)


@router.patch("/{workspace_id}")
async def update_workspace(
    workspace_id: str,
    body: UpdateWorkspaceRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    role = require_workspace_role(conn, workspace_id, user.user_id, "admin")
    row = conn.execute(
        "SELECT * FROM workspaces WHERE workspace_id = ?", (workspace_id,)
    ).fetchone()
    name = body.name.strip() if body.name else str(row["name"])
    theme = body.theme_id.strip() if body.theme_id else str(row["theme_id"])
    onboarding = (
        json.dumps(body.onboarding, separators=(",", ":"))
        if body.onboarding is not None
        else str(row["onboarding_json"])
    )
    ts = utc_now_iso()
    conn.execute(
        "UPDATE workspaces SET name = ?, theme_id = ?, onboarding_json = ?, updated_at = ? "
        "WHERE workspace_id = ?",
        (name, theme, onboarding, ts, workspace_id),
    )
    append_event(
        conn,
        "workspace.updated",
        f"user:{user.user_id}",
        {"workspace_id": workspace_id, "name": name, "theme_id": theme},
        created_at=ts,
    )
    conn.commit()
    updated = conn.execute(
        "SELECT * FROM workspaces WHERE workspace_id = ?", (workspace_id,)
    ).fetchone()
    return _workspace_dict(updated, role)


@router.get("/{workspace_id}/members")
async def list_members(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    rows = conn.execute(
        """
        SELECT m.user_id, m.role, m.created_at, u.display_name, u.email, u.avatar_id
        FROM workspace_members m
        JOIN users u ON u.user_id = m.user_id
        WHERE m.workspace_id = ?
        ORDER BY m.created_at ASC
        """,
        (workspace_id,),
    ).fetchall()
    return [dict(r) for r in rows]


@router.post("/{workspace_id}/members")
async def add_member(
    workspace_id: str,
    body: AddMemberRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    target = conn.execute("SELECT user_id FROM users WHERE user_id = ?", (body.user_id,)).fetchone()
    if not target:
        raise HTTPException(status_code=404, detail=f"User {body.user_id!r} not found.")
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO workspace_members (workspace_id, user_id, role, created_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(workspace_id, user_id) DO UPDATE SET role = excluded.role
        """,
        (workspace_id, body.user_id, body.role, ts),
    )
    append_event(
        conn,
        "workspace.member_added",
        f"user:{user.user_id}",
        {"workspace_id": workspace_id, "member_user_id": body.user_id, "role": body.role},
        created_at=ts,
    )
    conn.commit()
    return {"workspace_id": workspace_id, "user_id": body.user_id, "role": body.role}


@router.patch("/{workspace_id}/members/{member_user_id}")
async def update_member_role(
    workspace_id: str,
    member_user_id: str,
    body: UpdateMemberRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "owner")
    cur = conn.execute(
        "UPDATE workspace_members SET role = ? WHERE workspace_id = ? AND user_id = ?",
        (body.role, workspace_id, member_user_id),
    )
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Workspace member not found.")
    append_event(
        conn,
        "workspace.member_role_updated",
        f"user:{user.user_id}",
        {"workspace_id": workspace_id, "member_user_id": member_user_id, "role": body.role},
    )
    conn.commit()
    return {"workspace_id": workspace_id, "user_id": member_user_id, "role": body.role}


@router.get("/{workspace_id}/agents")
async def list_workspace_agents(
    workspace_id: str,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    rows = conn.execute(
        """
        SELECT agent_id, access_level
        FROM workspace_agent_access
        WHERE workspace_id = ?
        ORDER BY agent_id ASC
        """,
        (workspace_id,),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        profile = get_agent_profile(conn, str(r["agent_id"]), settings)
        profile["workspace_access_level"] = str(r["access_level"])
        out.append(profile)
    return out


@router.post("/{workspace_id}/agents")
async def grant_workspace_agent(
    workspace_id: str,
    body: GrantAgentRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    exists = conn.execute("SELECT 1 FROM agents WHERE agent_id = ?", (body.agent_id,)).fetchone()
    if not exists:
        raise HTTPException(status_code=404, detail=f"Agent {body.agent_id!r} not found.")
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO workspace_agent_access
            (workspace_id, agent_id, access_level, granted_by, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(workspace_id, agent_id) DO UPDATE SET
            access_level = excluded.access_level,
            granted_by = excluded.granted_by
        """,
        (workspace_id, body.agent_id, body.access_level, user.user_id, ts),
    )
    append_event(
        conn,
        "workspace.agent_granted",
        f"user:{user.user_id}",
        {
            "workspace_id": workspace_id,
            "agent_id": body.agent_id,
            "access_level": body.access_level,
        },
        created_at=ts,
    )
    conn.commit()
    return {
        "workspace_id": workspace_id,
        "agent_id": body.agent_id,
        "access_level": body.access_level,
    }


@router.post("/{workspace_id}/emergency-stop")
async def workspace_emergency_stop(
    workspace_id: str,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    ts = utc_now_iso()
    conn.execute(
        "UPDATE workspaces SET status = 'paused', emergency_stop = 1, updated_at = ? "
        "WHERE workspace_id = ?",
        (ts, workspace_id),
    )
    active = conn.execute(
        """
        SELECT mission_id, status FROM missions
        WHERE workspace_id = ? AND status IN ('queued', 'running', 'verifying', 'awaiting_approval')
        """,
        (workspace_id,),
    ).fetchall()
    ack_ids: list[str] = []
    outstanding_ids: list[str] = []
    for row in active:
        mid = str(row["mission_id"])
        st = str(row["status"])
        if st in ("queued", "awaiting_approval"):
            conn.execute(
                "UPDATE missions SET status = 'cancelled', "
                "error_text = 'Workspace emergency stop', "
                "finished_at = ?, updated_at = ? WHERE mission_id = ?",
                (ts, ts, mid),
            )
            ack_ids.append(mid)
        else:
            # Propagate cancellation directly to linked TaskEngine jobs and report truthfully.
            linked = conn.execute(
                "SELECT task_id FROM mission_task_links WHERE mission_id = ?", (mid,)
            ).fetchall()
            all_stopped = bool(linked)
            for link in linked:
                res = request.app.state.engine.stop_task(
                    str(link["task_id"]),
                    actor_id=f"user:{user.user_id}",
                    reason="Workspace emergency stop",
                )
                if res.get("status") not in ("cancelled", "completed", "failed"):
                    all_stopped = False
            if all_stopped:
                conn.execute(
                    "UPDATE missions SET status = 'cancelled', "
                    "error_text = 'Workspace emergency stop (task cancelled)', "
                    "finished_at = ?, updated_at = ? WHERE mission_id = ?",
                    (ts, ts, mid),
                )
                ack_ids.append(mid)
            else:
                conn.execute(
                    "UPDATE missions SET status = 'cancel_requested', "
                    "error_text = 'Emergency stop requested; awaiting in-flight call shutdown', "
                    "updated_at = ? WHERE mission_id = ?",
                    (ts, mid),
                )
                outstanding_ids.append(mid)
    append_event(
        conn,
        "control.workspace_emergency_stop",
        f"user:{user.user_id}",
        {
            "workspace_id": workspace_id,
            "acknowledged": ack_ids,
            "outstanding": outstanding_ids,
        },
        created_at=ts,
    )
    conn.execute(
        """
        INSERT INTO emergency_recovery_events (
            event_id, workspace_id, action, actor_user_id, checklist_json, reason, created_at
        ) VALUES (?, ?, 'stop', ?, '{}', 'Workspace emergency stop', ?)
        """,
        (f"rec_{secrets.token_hex(6)}", workspace_id, user.user_id, ts),
    )
    conn.commit()
    emit_outbox_event(
        conn,
        event_type="control.emergency_stop",
        actor_id=f"user:{user.user_id}",
        workspace_id=workspace_id,
        data={
            "new_work_blocked": True,
            "acknowledged_cancellations": ack_ids,
            "outstanding_cancellations": outstanding_ids,
        },
        bus=request.app.state.bus,
    )
    return {
        "workspace_id": workspace_id,
        "emergency_stop": True,
        "new_work_blocked": True,
        "acknowledged_cancellations": ack_ids,
        "outstanding_cancellations": outstanding_ids,
    }


@router.post("/{workspace_id}/resume")
async def workspace_resume(
    workspace_id: str,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    gov_row = conn.execute(
        "SELECT emergency_recovery_checklist_required "
        "FROM governance_settings WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchone()
    if gov_row and bool(gov_row["emergency_recovery_checklist_required"]):
        raise HTTPException(
            status_code=409,
            detail=(
                "Recovery checklist is enforced by governance policy. "
                "Use POST /api/workspaces/{workspace_id}/governance/recovery/resume."
            ),
        )
    ts = utc_now_iso()
    conn.execute(
        "UPDATE workspaces SET status = 'active', emergency_stop = 0, updated_at = ? "
        "WHERE workspace_id = ?",
        (ts, workspace_id),
    )
    append_event(
        conn,
        "control.workspace_resumed",
        f"user:{user.user_id}",
        {"workspace_id": workspace_id},
        created_at=ts,
    )
    conn.commit()
    emit_outbox_event(
        conn,
        event_type="control.resumed",
        actor_id=f"user:{user.user_id}",
        workspace_id=workspace_id,
        data={"status": "active"},
        bus=request.app.state.bus,
    )
    return {"workspace_id": workspace_id, "status": "active", "emergency_stop": False}
