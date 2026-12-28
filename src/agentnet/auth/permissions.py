"""Server-side RBAC, workspace scoping, and default agent access grant helpers."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from agentnet.db import utc_now_iso

ROLE_RANK: dict[str, int] = {
    "viewer": 1,
    "operator": 2,
    "admin": 3,
    "owner": 4,
}

ACCESS_RANK: dict[str, int] = {
    "visible": 1,
    "usable": 2,
    "admin": 3,
}

CORE_PUBLIC_AGENT_IDS = ("planner-alpha", "writer-beta", "solver-gamma")


def get_workspace_role(conn: Any, workspace_id: str, user_id: str) -> str | None:
    row = conn.execute(
        "SELECT role FROM workspace_members WHERE workspace_id = ? AND user_id = ?",
        (workspace_id, user_id),
    ).fetchone()
    return str(row["role"]) if row else None


def require_workspace_role(
    conn: Any, workspace_id: str, user_id: str, min_role: str = "viewer"
) -> str:
    """Enforce server-side membership and role; never trust client-supplied workspace IDs."""
    ws = conn.execute(
        "SELECT workspace_id FROM workspaces WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchone()
    if not ws:
        raise HTTPException(status_code=404, detail=f"Workspace {workspace_id!r} not found.")
    role = get_workspace_role(conn, workspace_id, user_id)
    if role is None:
        raise HTTPException(status_code=403, detail="Not a member of this workspace.")
    if ROLE_RANK.get(role, 0) < ROLE_RANK.get(min_role, 99):
        raise HTTPException(
            status_code=403,
            detail=f"Role {role!r} lacks required permission ({min_role!r} or higher).",
        )
    return role


def ensure_default_agent_grants(conn: Any, workspace_id: str, granted_by: str) -> None:
    """Grant newly created workspaces usable access to the core public ADK agents."""
    ts = utc_now_iso()
    for aid in CORE_PUBLIC_AGENT_IDS:
        exists = conn.execute("SELECT 1 FROM agents WHERE agent_id = ?", (aid,)).fetchone()
        if exists:
            conn.execute(
                """
                INSERT OR IGNORE INTO workspace_agent_access
                    (workspace_id, agent_id, access_level, granted_by, created_at)
                VALUES (?, ?, 'usable', ?, ?)
                """,
                (workspace_id, aid, granted_by, ts),
            )


def get_agent_access_level(conn: Any, workspace_id: str, agent_id: str) -> str | None:
    row = conn.execute(
        """
        SELECT access_level FROM workspace_agent_access
        WHERE workspace_id = ? AND agent_id = ?
        """,
        (workspace_id, agent_id),
    ).fetchone()
    return str(row["access_level"]) if row else None


def require_agent_access(
    conn: Any, workspace_id: str, agent_id: str, min_access: str = "visible"
) -> str:
    level = get_agent_access_level(conn, workspace_id, agent_id)
    if level is None or ACCESS_RANK.get(level, 0) < ACCESS_RANK.get(min_access, 99):
        raise HTTPException(
            status_code=403,
            detail=f"Workspace lacks {min_access!r} access to agent {agent_id!r}.",
        )
    return level
